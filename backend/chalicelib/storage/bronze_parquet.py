"""
Columnar (Parquet) copies of bronze snapshots, for cheap history queries.

The gzipped JSON written by ``chalicelib.storage.bronze_s3`` stays the
source of truth. Feeds whose bronze is a large full snapshot (e.g.
market.csgo.com's full export) also write one Parquet file per job,
under a separate ``<feed>_parquet`` prefix partitioned by snapshot date:

    s3://<S3_BRONZE_BUCKET>/<datasource>/<feed>_parquet/snapshot_date=<YYYY-MM-DD>/<job_id>.parquet

The Parquet file is derived data: it can be deleted and rebuilt from the
JSON at any time. Rows are sorted (e.g. by ``market_hash_name``) and
written in small row groups so readers such as DuckDB can skip most of a
file when filtering on the sort column, e.g.::

    SELECT * FROM read_parquet(
        's3://skinsense-raw-data-dev/market_csgo/item_listing_details_parquet/*/*.parquet',
        hive_partitioning = true, union_by_name = true)
    WHERE market_hash_name = 'AK-47 | Redline (Field-Tested)'

pyarrow is **not** in requirements.txt: the SQS consumer Lambda gets it from
the AWS SDK for pandas managed layer (see README, "Deploying"), and it is
imported lazily inside the functions below so the API and scheduler Lambdas
(which import the same modules but have no layer) still start.

Callers describe column types by name ('int64', 'float64', 'string',
'category', 'bool', 'timestamp') so they never import pyarrow themselves.
'category' is a dictionary-encoded string: use it for repetitive values
(constants such as job_id, or a handful of distinct values) to keep the
in-memory table small. Readers see it as an ordinary string column.

Memory: a full market.csgo.com export (~1.3M rows) is ~0.4 GB as Arrow.
``put_bronze_parquet`` sorts by computing sort indices and writing one
row group at a time, so it never holds a second sorted copy.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import date, datetime
from typing import TYPE_CHECKING

import boto3

from chalicelib.utils.config import get_s3_bronze_bucket

if TYPE_CHECKING:
    import pyarrow as pa

logger = logging.getLogger('chalice')

PARQUET_FEED_SUFFIX = '_parquet'
PARQUET_CONTENT_TYPE = 'application/vnd.apache.parquet'
DEFAULT_COMPRESSION = 'zstd'
# Small row groups keep each group's min/max range on the sort column
# narrow, so filtered reads skip most of the file (~26 groups for a
# 1.3M-row market.csgo.com export).
DEFAULT_ROW_GROUP_SIZE = 50_000

_UNSET = object()


def bronze_parquet_key(datasource: str, feed: str, snapshot_date: date, job_id: str) -> str:
    """
    Builds the S3 key for a bronze Parquet snapshot.

    Returns:
        str: '<datasource>/<feed>_parquet/snapshot_date=<YYYY-MM-DD>/<job_id>.parquet'.
    """
    return (
        f"{datasource.strip('/')}/{feed.strip('/')}{PARQUET_FEED_SUFFIX}/"
        f"snapshot_date={snapshot_date.isoformat()}/{str(job_id).strip('/')}.parquet"
    )


def _arrow_type(type_name: str):
    import pyarrow as pa

    types = {
        'int64': pa.int64(),
        'float64': pa.float64(),
        'string': pa.string(),
        'category': pa.dictionary(pa.int32(), pa.string()),
        'bool': pa.bool_(),
        'timestamp': pa.timestamp('s', tz='UTC'),
    }
    if type_name not in types:
        raise ValueError(f"Unknown Parquet column type {type_name!r}; expected one of {sorted(types)}")
    return types[type_name]


def _coerce(value, type_name: str):
    """
    Converts one raw JSON value to the column's Python type. Returns
    ``_UNSET`` when the value cannot be represented (the caller stores null
    and counts it; the JSON bronze still holds the original).
    """
    if value is None:
        return None
    try:
        if type_name in ('string', 'category'):
            return value if isinstance(value, str) else json.dumps(value)
        if type_name == 'int64':
            if isinstance(value, bool):
                return int(value)
            if isinstance(value, int):
                return value
            if isinstance(value, float):
                return int(value) if value.is_integer() else _UNSET
            if isinstance(value, str):
                return int(value) if value.strip() else None
            return _UNSET
        if type_name == 'float64':
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
            if isinstance(value, str):
                return float(value) if value.strip() else None
            return _UNSET
        if type_name == 'bool':
            return value if isinstance(value, bool) else _UNSET
        if type_name == 'timestamp':
            return value if isinstance(value, datetime) else _UNSET
    except (TypeError, ValueError):
        return _UNSET
    return _UNSET


def rows_to_arrow_table(
    columns: list[str],
    rows: list,
    schema: dict[str, str],
    constants: dict[str, object] | None = None,
    drop: tuple[str, ...] | list[str] = (),
) -> 'pa.Table':
    """
    Builds an Arrow table from raw bronze rows.

    Rows may be positional arrays (zipped with ``columns``, e.g.
    market.csgo.com's index ``format``) or dicts. Every column in
    ``schema`` is always present with its declared type (null where the
    source lacks it), so files from different jobs share one schema even
    when the provider adds or drops columns. Source columns missing from
    ``schema`` are kept as strings unless listed in ``drop``. Values that cannot
    be converted to their column type are stored as null and logged once
    per table.

    Args:
        columns: Source column order for positional rows.
        rows: The raw rows exactly as stored in bronze JSON.
        schema: Column name -> type name ('int64', 'float64', 'string',
            'category', 'bool', 'timestamp'), in output column order.
        constants: Column name -> value repeated on every row (e.g.
            job_id, snapshot_ts). Each name must be in ``schema``.
        drop: Source columns to leave out of the Parquet copy entirely
            (they remain in the bronze JSON). Must not be in ``schema``.

    Returns:
        pyarrow.Table
    """
    import pyarrow as pa

    constants = constants or {}
    unknown_constants = [name for name in constants if name not in schema]
    if unknown_constants:
        raise ValueError(f"Constant column(s) not in schema: {', '.join(unknown_constants)}")

    overlap = [name for name in drop if name in schema]
    if overlap:
        raise ValueError(f"Dropped column(s) also in schema: {', '.join(overlap)}")

    source_columns = list(columns)
    if not source_columns:
        for row in rows:
            if isinstance(row, dict):
                source_columns.extend(k for k in row if k not in source_columns)
    output_types = dict(schema)
    for name in source_columns:
        if name not in drop:
            output_types.setdefault(name, 'string')

    values: dict[str, list] = {name: [] for name in output_types}
    failures: Counter = Counter()
    for row in rows:
        record = dict(zip(source_columns, row)) if isinstance(row, (list, tuple)) else (row or {})
        for name, type_name in output_types.items():
            raw = constants[name] if name in constants else record.get(name)
            value = _coerce(raw, type_name)
            if value is _UNSET:
                failures[name] += 1
                value = None
            values[name].append(value)

    if failures:
        logger.warning(
            "Parquet conversion stored null for unconvertible values: %s",
            ', '.join(f"{name}={count}" for name, count in sorted(failures.items())),
        )

    arrays = {}
    for name, type_name in output_types.items():
        if type_name == 'category':
            arrays[name] = pa.array(values[name], type=pa.string()).dictionary_encode()
        else:
            arrays[name] = pa.array(values[name], type=_arrow_type(type_name))
        values[name] = None  # free the Python list as soon as it is converted
    return pa.table(arrays)


def put_bronze_parquet(
    datasource: str,
    feed: str,
    job_id: str,
    snapshot_date: date,
    tables: list['pa.Table'],
    sort_by: str | None = None,
    row_group_size: int = DEFAULT_ROW_GROUP_SIZE,
    compression: str = DEFAULT_COMPRESSION,
) -> str | None:
    """
    Concatenates one job's tables, sorts them, and uploads a single
    Parquet file to the bronze bucket.

    Re-running the same job overwrites the same key, so SQS retries are
    idempotent. Tables with differing extra (string) columns are unified
    by name; missing columns become null.

    Args:
        datasource: Datasource slug, e.g. 'market_csgo'.
        feed: Feed name, e.g. 'item_listing_details' (stored under
            '<feed>_parquet').
        job_id: The bronze-load job's job_log_details.job_id.
        snapshot_date: UTC date of the snapshot (the partition value).
        tables: Arrow tables from ``rows_to_arrow_table``.
        sort_by: Column to sort rows by before writing (enables row-group
            skipping when filtering on it). None keeps arrival order.
        row_group_size: Max rows per row group.
        compression: Parquet codec.

    Returns:
        str | None: The object URI, or None when ``tables`` is empty
        (nothing is written).

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    bucket = get_s3_bronze_bucket()
    if not tables:
        logger.warning("No tables to write for %s/%s job %s; skipping Parquet", datasource, feed, job_id)
        return None

    # Zero-copy concat; unify so every chunk's dictionary columns share one
    # dictionary (required to write them as one Parquet column).
    table = pa.concat_tables(tables, promote_options='default').unify_dictionaries()

    sink = pa.BufferOutputStream()
    with pq.ParquetWriter(sink, table.schema, compression=compression) as writer:
        if sort_by:
            # Sort via indices, materializing one row group at a time rather
            # than a full sorted copy of the table.
            order = pc.sort_indices(table, sort_keys=[(sort_by, 'ascending')])
            for start in range(0, table.num_rows, row_group_size):
                writer.write_table(table.take(order.slice(start, row_group_size)))
        else:
            writer.write_table(table, row_group_size=row_group_size)
    body = sink.getvalue().to_pybytes()

    key = bronze_parquet_key(datasource, feed, snapshot_date, job_id)
    boto3.client('s3').put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType=PARQUET_CONTENT_TYPE,
    )
    return f"s3://{bucket}/{key}"
