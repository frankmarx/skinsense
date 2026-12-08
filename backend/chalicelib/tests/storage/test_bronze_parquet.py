import io
from datetime import date, datetime, timezone

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from chalicelib.storage.bronze_parquet import (
    bronze_parquet_key,
    put_bronze_parquet,
    rows_to_arrow_table,
)

JOB_ID = "44444444-4444-4444-4444-444444444444"
SNAPSHOT = datetime(2026, 12, 1, 3, 4, 5, tzinfo=timezone.utc)
SCHEMA = {
    'job_id': 'string',
    'snapshot_ts': 'timestamp',
    'name': 'string',
    'price': 'int64',
    'float': 'float64',
}
COLUMNS = ['price', 'name', 'float']


def _read_parquet(bucket: str, key: str) -> pa.Table:
    body = boto3.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
    return pq.read_table(io.BytesIO(body))


def test_bronze_parquet_key_format():
    """Keys follow <datasource>/<feed>_parquet/snapshot_date=<date>/<job_id>.parquet."""
    assert bronze_parquet_key("market_csgo", "item_listing_details", date(2026, 12, 1), JOB_ID) == \
        f"market_csgo/item_listing_details_parquet/snapshot_date=2026-12-01/{JOB_ID}.parquet"


def test_rows_to_arrow_table_types_constants_and_coercion():
    """Positional rows are zipped with the column order and typed by the
    schema; constants repeat on every row; string floats are parsed; empty
    strings and unconvertible values become null."""
    rows = [
        [215, "P90 | Freight (Minimal Wear)", "0.13564965128897"],
        [2740, "AWP | Acheron (Minimal Wear)", None],
        ["not-a-number", "Sticker", ""],
    ]
    conversion = rows_to_arrow_table(COLUMNS, rows, SCHEMA, constants={'job_id': JOB_ID, 'snapshot_ts': SNAPSHOT})
    table = conversion.table

    assert table.column_names == ['job_id', 'snapshot_ts', 'name', 'price', 'float']
    assert table.schema.field('price').type == pa.int64()
    assert table.schema.field('float').type == pa.float64()
    assert table.schema.field('snapshot_ts').type == pa.timestamp('s', tz='UTC')
    assert table.column('job_id').to_pylist() == [JOB_ID] * 3
    assert table.column('price').to_pylist() == [215, 2740, None]
    assert table.column('float').to_pylist() == [0.13564965128897, None, None]
    # Only the unconvertible price counts as bad; an empty string is null.
    assert conversion.bad_rows == 1
    assert conversion.problems == {'price': 1}


def test_rows_to_arrow_table_counts_misshapen_rows():
    """Positional rows of the wrong length are zipped as far as they go and
    rows that are neither lists nor dicts become all-null; each counts as
    one bad row, even with several problems."""
    rows = [
        [1, "A", "0.5"],          # fine
        [2, "B"],                 # too short
        [3, "C", "0.1", "extra"],  # too long
        "garbage",                # not a row
        ["x", "D", "y"],          # two unconvertible values, one row
    ]
    conversion = rows_to_arrow_table(COLUMNS, rows, SCHEMA)

    assert conversion.table.num_rows == 5
    assert conversion.table.column('name').to_pylist() == ["A", "B", "C", None, "D"]
    assert conversion.bad_rows == 4
    assert conversion.problems == {'_row_length': 2, '_not_a_row': 1, 'price': 1, 'float': 1}


def test_rows_to_arrow_table_keeps_unknown_and_fills_missing_columns():
    """A column the provider adds is kept as a string; a schema column the
    source lacks is present as all-null with its declared type."""
    table = rows_to_arrow_table(['price', 'name', 'new_col'], [[1, "A", {"x": 1}]], SCHEMA).table

    assert table.column('new_col').to_pylist() == ['{"x": 1}']
    assert table.schema.field('new_col').type == pa.string()
    assert table.column('float').to_pylist() == [None]
    assert table.schema.field('float').type == pa.float64()


def test_rows_to_arrow_table_drops_listed_columns():
    """Columns in ``drop`` are left out entirely instead of kept as strings,
    and a dropped column may not also be declared in the schema."""
    table = rows_to_arrow_table(['price', 'name', 'cert'], [[1, "A", "ABCDEF"]], SCHEMA, drop=('cert',)).table
    assert 'cert' not in table.column_names
    with pytest.raises(ValueError, match="also in schema"):
        rows_to_arrow_table(COLUMNS, [], SCHEMA, drop=('price',))


def test_rows_to_arrow_table_rejects_constant_outside_schema():
    with pytest.raises(ValueError, match="not in schema"):
        rows_to_arrow_table(COLUMNS, [], SCHEMA, constants={'nope': 1})


def test_put_bronze_parquet_sorts_unifies_and_overwrites(mock_s3):
    """Tables are concatenated (extra columns unified by name), sorted by
    the sort column, written in row groups, and a re-run overwrites the
    same single object."""
    first = rows_to_arrow_table(COLUMNS, [[3, "C", None], [1, "A", None]], SCHEMA).table
    second = rows_to_arrow_table(COLUMNS + ['extra'], [[2, "B", None, "x"]], SCHEMA).table

    uri = put_bronze_parquet(
        "market_csgo", "item_listing_details", JOB_ID, date(2026, 12, 1),
        [first, second], sort_by='name', row_group_size=2,
    )
    key = f"market_csgo/item_listing_details_parquet/snapshot_date=2026-12-01/{JOB_ID}.parquet"
    assert uri == f"s3://{mock_s3}/{key}"

    head = boto3.client("s3").head_object(Bucket=mock_s3, Key=key)
    assert head["ContentType"] == "application/vnd.apache.parquet"

    table = _read_parquet(mock_s3, key)
    assert table.column('name').to_pylist() == ["A", "B", "C"]
    assert table.column('extra').to_pylist() == [None, "x", None]
    body = boto3.client("s3").get_object(Bucket=mock_s3, Key=key)["Body"].read()
    assert pq.ParquetFile(io.BytesIO(body)).metadata.num_row_groups == 2

    put_bronze_parquet(
        "market_csgo", "item_listing_details", JOB_ID, date(2026, 12, 1),
        [rows_to_arrow_table(COLUMNS, [[9, "Z", None]], SCHEMA).table], sort_by='name',
    )
    listing = boto3.client("s3").list_objects_v2(Bucket=mock_s3, Prefix="market_csgo/item_listing_details_parquet/")
    assert listing["KeyCount"] == 1
    assert _read_parquet(mock_s3, key).column('name').to_pylist() == ["Z"]


def test_put_bronze_parquet_with_no_tables_writes_nothing(mock_s3):
    assert put_bronze_parquet("market_csgo", "item_listing_details", JOB_ID, date(2026, 12, 1), []) is None
    listing = boto3.client("s3").list_objects_v2(Bucket=mock_s3, Prefix="market_csgo/")
    assert listing["KeyCount"] == 0
