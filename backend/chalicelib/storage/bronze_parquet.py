"""
Columnar (Parquet) copies of bronze snapshots, for cheap history queries.

The gzipped JSON written by ``chalicelib.storage.bronze_s3`` stays the
source of truth. Feeds whose bronze is a large full snapshot (e.g.
market.csgo.com's full export) also write one Parquet file per operation,
under a separate ``<feed>_parquet`` prefix partitioned by snapshot date:

    s3://<S3_BRONZE_BUCKET>/<datasource>/<feed>_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet

The Parquet file is derived data: it can be deleted and rebuilt from the
JSON at any time. Rows are sorted (e.g. by ``market_hash_name``) and
written in small row groups so readers such as DuckDB can skip most of a
file when filtering on the sort column, e.g.::

    SELECT * FROM read_parquet(
        's3://skinsense-raw-data-dev/market_csgo/item_listing_details_parquet/*/*.parquet',
        hive_partitioning = true, union_by_name = true)
    WHERE market_hash_name = 'AK-47 | Redline (Field-Tested)'

pyarrow is **not** in requirements.txt: the SQS consumer Lambda gets it from
the AWS SDK for pandas managed layer (see docs/development.md, "Upgrading the pyarrow layer"), and it is
imported lazily inside the functions below so the API and scheduler Lambdas
(which import the same modules but have no layer) still start.

Callers describe column types by name ('int64', 'float64', 'string',
'category', 'bool', 'timestamp') so they never import pyarrow themselves.
'category' is a dictionary-encoded string: use it for repetitive values
(constants such as op_id, or a handful of distinct values) to keep the
in-memory table small. Readers see it as an ordinary string column.

``get_bronze_parquet`` reads an operation's file back (e.g. for silver), with
column projection and row-group filtering; ``latest_bronze_parquet`` finds
a feed's most recently written snapshot (e.g. for a feed that reuses
another feed's bronze).

Memory: a full market.csgo.com export (~1.3M rows) is ~0.4 GB as Arrow
(budget in docs/flows/parquet-snapshots.md).
``put_bronze_parquet`` sorts by computing sort indices and writing one
row group at a time, so it never holds a second sorted copy.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import date, datetime
from typing import TYPE_CHECKING, NamedTuple

import boto3

from chalicelib.utils.config import get_s3_bronze_bucket

if TYPE_CHECKING:
    import pyarrow as pa

logger = logging.getLogger('chalice')

PARQUET_FEED_SUFFIX = '_parquet'
PARQUET_CONTENT_TYPE = 'application/vnd.apache.parquet'
# Snappy, not zstd: the sqs-consumer's pyarrow comes from the AWS SDK for
# pandas layer, which is built without zstd ("Support for codec 'zstd' not
# built"). Snappy is the layer's own default. A zstd file written locally
# can't be read in Lambda either.
DEFAULT_COMPRESSION = 'snappy'
# Small row groups keep each group's min/max range on the sort column
# narrow, so filtered reads skip most of the file (~26 groups for a
# 1.3M-row market.csgo.com export).
DEFAULT_ROW_GROUP_SIZE = 50_000

_UNSET = object()

# Breakdown keys for row-level problems (column names cover value-level ones).
BAD_ROW_LENGTH = '_row_length'
BAD_ROW_SHAPE = '_not_a_row'


class ArrowConversion(NamedTuple):
    """Result of ``rows_to_arrow_table``."""
    table: 'pa.Table'
    # Rows with at least one problem (a value stored as null because it
    # could not be converted, a positional row whose length differs from
    # the column list, or a row that is neither a list nor a dict).
    bad_rows: int
    # Problem counts by column name, plus BAD_ROW_LENGTH / BAD_ROW_SHAPE.
    # One bad row can count under several keys.
    problems: Counter


def bronze_parquet_key(datasource: str, feed: str, snapshot_date: date, op_id: str) -> str:
    """
    Builds the S3 key for a bronze Parquet snapshot.

    Returns:
        str: '<datasource>/<feed>_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet'.
    """
    return (
        f"{datasource.strip('/')}/{feed.strip('/')}{PARQUET_FEED_SUFFIX}/"
        f"snapshot_date={snapshot_date.isoformat()}/{str(op_id).strip('/')}.parquet"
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
) -> ArrowConversion:
    """
    Builds an Arrow table from raw bronze rows and counts the bad ones.

    Rows may be positional arrays (zipped with ``columns``, e.g.
    market.csgo.com's index ``format``) or dicts. Every column in
    ``schema`` is always present with its declared type (null where the
    source lacks it), so files from different operations share one schema even
    when the provider adds or drops columns. Source columns missing from
    ``schema`` are kept as strings unless listed in ``drop``. Values that cannot
    be converted to their column type are stored as null and logged once
    per table. Positional rows longer or shorter than ``columns`` are
    zipped as far as they go; rows that are neither lists nor dicts become
    all-null. Each of these counts as a bad row (the JSON bronze still
    holds the original).

    Args:
        columns: Source column order for positional rows.
        rows: The raw rows exactly as stored in bronze JSON.
        schema: Column name -> type name ('int64', 'float64', 'string',
            'category', 'bool', 'timestamp'), in output column order.
        constants: Column name -> value repeated on every row (e.g.
            op_id, snapshot_ts). Each name must be in ``schema``.
        drop: Source columns to leave out of the Parquet copy entirely
            (they remain in the bronze JSON). Must not be in ``schema``.

    Returns:
        ArrowConversion: the table, the number of bad rows, and problem
        counts by column.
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
    problems: Counter = Counter()
    bad_rows = 0
    for row in rows:
        row_ok = True
        if isinstance(row, (list, tuple)):
            record = dict(zip(source_columns, row))
            if len(row) != len(source_columns):
                problems[BAD_ROW_LENGTH] += 1
                row_ok = False
        elif isinstance(row, dict):
            record = row
        else:
            record = {}
            problems[BAD_ROW_SHAPE] += 1
            row_ok = False
        for name, type_name in output_types.items():
            raw = constants[name] if name in constants else record.get(name)
            value = _coerce(raw, type_name)
            if value is _UNSET:
                problems[name] += 1
                row_ok = False
                value = None
            values[name].append(value)
        if not row_ok:
            bad_rows += 1

    if problems:
        logger.warning(
            "Parquet conversion found %d bad row(s): %s",
            bad_rows,
            ', '.join(f"{name}={count}" for name, count in sorted(problems.items())),
        )

    arrays = {}
    for name, type_name in output_types.items():
        if type_name == 'category':
            arrays[name] = pa.array(values[name], type=pa.string()).dictionary_encode()
        else:
            arrays[name] = pa.array(values[name], type=_arrow_type(type_name))
        values[name] = None  # free the Python list as soon as it is converted
    return ArrowConversion(pa.table(arrays), bad_rows, problems)


def put_bronze_parquet(
    datasource: str,
    feed: str,
    op_id: str,
    snapshot_date: date,
    tables: list['pa.Table'],
    sort_by: str | None = None,
    row_group_size: int = DEFAULT_ROW_GROUP_SIZE,
    compression: str = DEFAULT_COMPRESSION,
) -> str | None:
    """
    Concatenates one operation's tables, sorts them, and uploads a single
    Parquet file to the bronze bucket.

    Re-running the same operation overwrites the same key, so SQS retries are
    idempotent. Tables with differing extra (string) columns are unified
    by name; missing columns become null.

    Args:
        datasource: Datasource slug, e.g. 'market_csgo'.
        feed: Feed name, e.g. 'item_listing_details' (stored under
            '<feed>_parquet').
        op_id: The bronze-load operation's operation_log_details.op_id.
        snapshot_date: UTC date of the snapshot (the partition value).
        tables: Arrow tables (``rows_to_arrow_table(...).table``).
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
        logger.warning("No tables to write for %s/%s operation %s; skipping Parquet", datasource, feed, op_id)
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

    key = bronze_parquet_key(datasource, feed, snapshot_date, op_id)
    boto3.client('s3').put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType=PARQUET_CONTENT_TYPE,
    )
    return f"s3://{bucket}/{key}"


def get_bronze_parquet(
    datasource: str,
    feed: str,
    op_id: str,
    snapshot_date: date,
    columns: list[str] | None = None,
    filters=None,
) -> 'pa.Table | None':
    """
    Reads one operation's bronze Parquet snapshot, optionally projected to
    ``columns`` and filtered with pyarrow ``filters`` (e.g.
    ``[('market_hash_name', 'in', names)]``).

    The object is downloaded whole, then read with the filters pushed down
    to row groups: on a file sorted by the filter column, only the few
    row groups whose min/max range can match are decoded.

    Args:
        datasource: Datasource slug, e.g. 'market_csgo'.
        feed: Feed name, e.g. 'item_listing_details'.
        op_id: The bronze-load operation's operation_log_details.op_id.
        snapshot_date: The partition date the file was written under.
        columns: Columns to read; None reads all.
        filters: pyarrow.parquet filter expression; None reads all rows.

    Returns:
        pyarrow.Table | None: The rows, or None when the operation has no Parquet
        snapshot (e.g. it was written before Parquet existed).

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq
    from botocore.exceptions import ClientError

    bucket = get_s3_bronze_bucket()
    key = bronze_parquet_key(datasource, feed, snapshot_date, op_id)
    logger.info(f"Reading bronze data from S3: s3://{bucket}/{key}.")
    try:
        obj = boto3.client('s3').get_object(Bucket=bucket, Key=key)
    except ClientError as e:
        if e.response.get('Error', {}).get('Code') in ('NoSuchKey', '404'):
            return None
        raise
    return pq.read_table(pa.BufferReader(obj['Body'].read()), columns=columns, filters=filters)


class ParquetSnapshot(NamedTuple):
    """One bronze Parquet snapshot's location (see ``bronze_parquet_key``)."""
    snapshot_date: date
    op_id: str


def latest_bronze_parquet(datasource: str, feed: str) -> ParquetSnapshot | None:
    """
    Finds the most recently written Parquet snapshot of a feed, by the
    object's S3 LastModified time (several operations can share a snapshot date).

    Args:
        datasource: Datasource slug, e.g. 'market_csgo'.
        feed: Feed name, e.g. 'item_listing_details'.

    Returns:
        ParquetSnapshot | None: The newest snapshot's date and operation ID, or
        None when the feed has no Parquet snapshot.

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    bucket = get_s3_bronze_bucket()
    prefix = f"{datasource.strip('/')}/{feed.strip('/')}{PARQUET_FEED_SUFFIX}/"
    latest = None
    paginator = boto3.client('s3').get_paginator('list_objects_v2')
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get('Contents', []):
            if obj['Key'].endswith('.parquet') and (latest is None or obj['LastModified'] > latest['LastModified']):
                latest = obj
    if latest is None:
        return None
    partition, filename = latest['Key'][len(prefix):].split('/', 1)
    return ParquetSnapshot(
        snapshot_date=date.fromisoformat(partition.removeprefix('snapshot_date=')),
        op_id=filename.removesuffix('.parquet'),
    )
