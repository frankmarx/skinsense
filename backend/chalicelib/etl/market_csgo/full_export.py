"""
Shared extract + bronze stages for every market.csgo.com feed built on the
full export (``/api/full-export/USD.json`` and its chunks).

The full export is the only market.csgo.com endpoint that carries the item
category (``type``), so both the listing-detail feed and the item master
feed download it. Each feed keeps its own bronze copy under its own feed
name, so every event can be re-run from its own bronze objects:

- ``market_csgo/<feed>/<job_id>/index.json.gz`` — the raw index (current
  chunk list + column order).
- ``market_csgo/<feed>/<job_id>/<chunk_name>.json.gz`` — each chunk's raw
  positional-array rows, verbatim.
- ``market_csgo/<feed>_parquet/snapshot_date=<YYYY-MM-DD>/<job_id>.parquet``
  — one Parquet copy of the whole snapshot, sorted by market_hash_name,
  which is what the silver transforms read.

Subclasses set ``feed`` and implement ``silver_transform``; they read the
Parquet snapshot back with ``read_snapshot``.
"""
from collections import Counter
from datetime import datetime, timezone

from chalicelib.connectors.market_csgo.client import (
    get_full_export_chunk,
    get_full_export_index,
)
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.storage.bronze_parquet import (
    bronze_parquet_key,
    get_bronze_parquet,
    put_bronze_parquet,
    rows_to_arrow_table,
)
from chalicelib.storage.bronze_s3 import (
    bronze_file_key,
    get_bronze,
    put_bronze_file,
)
from chalicelib.utils.config import get_s3_bronze_bucket

DATASOURCE = 'market_csgo'
INDEX_FILENAME = 'index'

# market.csgo.com datasource row (FK target for silver rows).
MARKET_CSGO_DATASOURCE_ID = '3'
MARKET_CSGO_DATASOURCE_NAME = 'market.csgo.com'
MARKET_CSGO_DATASOURCE_URL = 'https://market.csgo.com'

# Column types for the Parquet snapshot. Source columns are kept under
# their API names with native units (price/old_price in USD mills, stamp as
# the raw UTC+3 string); job_id/snapshot_ts/chunk_name are added lineage.
# Columns the provider adds later are kept as strings automatically.
PARQUET_SCHEMA = {
    'job_id': 'category',
    'snapshot_ts': 'timestamp',
    'chunk_name': 'category',
    'price': 'int64',
    'id': 'int64',
    'market_hash_name': 'string',
    'classid': 'int64',
    'instanceid': 'int64',
    'asset': 'int64',
    'old_price': 'int64',
    'stamp': 'string',
    'base_id': 'int64',
    'float': 'float64',
    'phase': 'category',
    'paintseed': 'int64',
    'paintindex': 'int64',
    'stickers': 'string',
    'type': 'category',
    'chance_to_transfer': 'float64',
    'source': 'category',
}
PARQUET_SORT_COLUMN = 'market_hash_name'
# Left out of the Parquet copy (still in the bronze JSON). Measured across
# two exports 6 days apart: inspect_certificate is a per-item encoding that
# duplicates asset/float/paintseed/stickers (~47% of the file);
# real_instance equals instanceid on all but ~0.01% of rows.
PARQUET_DROP_COLUMNS = ('inspect_certificate', 'real_instance')


def snapshot_ts(index_time) -> datetime:
    """
    The snapshot time from the index 'time' field (unix epoch seconds, UTC),
    falling back to now when the index lacks it.
    """
    try:
        return datetime.fromtimestamp(int(index_time), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return datetime.now(timezone.utc).replace(microsecond=0)


class MarketCsgoFullExportETL(FeedETL):
    """Extract + bronze stages shared by the market.csgo.com full-export
    feeds. Subclasses set ``feed`` and implement ``silver_transform``."""

    feed: str = ''

    def extract(self, **params) -> dict:
        """
        Fetches the full-export index (current chunk list + column order).

        Chunks are downloaded during bronze_load (one at a time, throttled
        under the provider's hard 5 req/s limit) so memory stays bounded:
        the full export is ~137 chunks × 10,000 rows (~300MB parsed).
        Returns the raw index exactly as the API returned it.

        Accepts the pipeline params for signature compatibility; feeds
        apply any filters in ``silver_transform`` only.
        """
        self.log("Extracting full-export index from market.csgo.com")
        index = get_full_export_index()
        self.log(
            f"Index: {len(index.get('items', []))} chunk(s), "
            f"format of {len(index.get('format', []))} column(s)"
        )
        return index

    def count_records(self, raw_data) -> int | None:
        """The extract payload is the index document; its record count is
        the number of chunk files it enumerates."""
        if isinstance(raw_data, dict):
            return len(raw_data.get('items', []))
        return None

    def bronze_load(self, raw_data: dict, job_id: str) -> int:
        """
        Writes the index and every chunk to the S3 bronze layer for this job.

        The index goes to ``market_csgo/<feed>/<job_id>/index.json.gz`` and
        each chunk's rows verbatim to
        ``market_csgo/<feed>/<job_id>/<chunk_name>.json.gz``; re-running the
        same job overwrites the same keys, so SQS retries are idempotent.

        After every JSON object is stored, the whole snapshot is also
        written as one Parquet file sorted by ``market_hash_name``
        (``market_csgo/<feed>_parquet/snapshot_date=<date>/<job_id>.parquet``,
        date from the index ``time``), with each chunk's rows zipped with
        this job's own index ``format``. Chunks are kept in memory as Arrow
        tables until the end so the file can be sorted; the SQS consumer's
        memory is sized for a full export.

        Rows the Parquet copy could not take cleanly (a value that does not
        fit its column type and was stored as null, or a row whose length
        does not match the index ``format``) are counted and noted on the
        job as ``bad_rows=<n> (<column>=<count>, ...)``. They are still
        written; the JSON objects hold the originals.

        Returns:
            int: The number of raw chunk rows written to bronze (the index
            object is metadata and is not counted).
        """
        chunk_names = raw_data.get('items', [])
        columns = raw_data.get('format', [])
        snapshot = snapshot_ts(raw_data.get('time'))
        self.log(f"Writing full-export index and {len(chunk_names)} chunk(s) to bronze S3 for job {job_id}")
        put_bronze_file(DATASOURCE, self.feed, job_id, INDEX_FILENAME, raw_data)
        rows_written = 0
        bad_rows = 0
        problems: Counter = Counter()
        tables = []
        for chunk_name in chunk_names:
            rows = get_full_export_chunk(chunk_name)
            rows_written += len(rows)
            put_bronze_file(DATASOURCE, self.feed, job_id, chunk_name, rows)
            conversion = rows_to_arrow_table(
                columns,
                rows,
                PARQUET_SCHEMA,
                constants={
                    'job_id': str(job_id),
                    'snapshot_ts': snapshot,
                    'chunk_name': chunk_name.removesuffix('.json'),
                },
                drop=PARQUET_DROP_COLUMNS,
            )
            tables.append(conversion.table)
            bad_rows += conversion.bad_rows
            problems.update(conversion.problems)
        prefix_uri = f"s3://{get_s3_bronze_bucket()}/{DATASOURCE}/{self.feed}/{job_id}"
        self.log(f"Bronze objects written under: {prefix_uri}")

        parquet_uri = put_bronze_parquet(
            DATASOURCE, self.feed, job_id, snapshot.date(), tables, sort_by=PARQUET_SORT_COLUMN
        )
        self.log(f"Bronze Parquet snapshot written to: {parquet_uri}")
        self.note_bad_rows(bad_rows, problems)
        return rows_written

    def read_snapshot(self, job_id: str, columns: list[str], filters=None):
        """
        Reads this feed's bronze Parquet snapshot for ``job_id``, projected
        to ``columns`` and filtered with pyarrow ``filters``. The snapshot
        date comes from the job's bronze index ``time``.

        Returns:
            tuple[pyarrow.Table, str]: The rows and the snapshot's s3:// URI.

        Raises:
            FileNotFoundError: If the job has no bronze Parquet snapshot.
        """
        index = get_bronze(bronze_file_key(DATASOURCE, self.feed, job_id, INDEX_FILENAME))
        snapshot_date = snapshot_ts(index.get('time')).date()
        parquet_uri = f"s3://{get_s3_bronze_bucket()}/{bronze_parquet_key(DATASOURCE, self.feed, snapshot_date, job_id)}"
        table = get_bronze_parquet(DATASOURCE, self.feed, job_id, snapshot_date, columns=columns, filters=filters)
        if table is None:
            raise FileNotFoundError(f"No bronze Parquet snapshot for job {job_id}: {parquet_uri}")
        return table, parquet_uri
