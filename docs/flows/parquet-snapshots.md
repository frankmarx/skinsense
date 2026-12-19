# Parquet listing snapshots

How each market.csgo.com full export gets stored as one Parquet file so any day's listings can be looked up later without re-downloading, and where memory goes on the way. [Diagram](parquet-snapshots.html). Code: `backend/chalicelib/storage/bronze_parquet.py` and `etl/market_csgo/item_listing_details.py`.

## Why Parquet

The full export is about 1.1 to 1.4M listings in about 137 gzipped JSON chunks. JSON is the source of truth, but reading one item's history from it means opening every chunk of every day. The Parquet copy is one file per export, sorted by `market_hash_name`, so a reader can skip almost all of it. It is derived data: it can be deleted and rebuilt from the JSON at any time.

## 1. Write (in `bronze_load`)

Runs in the `market_csgo_item_listing_details` job, on the consumer Lambda (the only Lambda with pyarrow).

1. **Index.** `extract` fetches only the index: the chunk list, the column order (`format`) and the export `time`. The index is saved as `<op_id>/index.json.gz`.
2. **Chunks, one at a time.** For each chunk, `bronze_load` downloads it (throttled to at most 4 requests/s; more than 5/s gets the key deleted), saves it verbatim as `<op_id>/<chunk>.json.gz`, and converts it to an Arrow table with `rows_to_arrow_table`. The parsed JSON for that chunk is then dropped; only the Arrow table is kept.
3. **Conversion rules.**
   - Columns get fixed types from `PARQUET_SCHEMA`, so every file shares one schema even if the provider adds or drops columns. New provider columns are kept as strings.
   - Three columns are added on every row: `op_id`, `snapshot_ts` (the export `time`) and `chunk_name`.
   - `inspect_certificate` (about 47% of the data, duplicating other columns) and `real_instance` (equals `instanceid` on all but about 0.01% of rows) are dropped. They stay in the JSON.
   - Values stay in native units: `price` and `old_price` in mills, `stamp` as the raw UTC+3 string.
   - Repetitive strings (`op_id`, `chunk_name`, `phase`, `type`, `source`) are dictionary-encoded to keep the table small.
   - A value that doesn't fit its type is stored as null and counted as a bad row, as is a row whose length doesn't match `format`. The counts go on the operation ([pipeline-run.md](pipeline-run.md#bad-rows)).
4. **Sort and write.** `put_bronze_parquet` concatenates the chunk tables (zero-copy), computes sort indices on `market_hash_name`, and writes 50,000-row groups one at a time from those indices (about 26 groups per export), so a second sorted copy of the table never exists. Compression is snappy: the Lambda layer's pyarrow is built without zstd, and a zstd file written locally can't be read in Lambda either.
5. **Upload.** The file goes to:

   ```
   s3://<bucket>/market_csgo/item_listing_details_parquet/snapshot_date=<YYYY-MM-DD>/<op_id>.parquet
   ```

   The date is the export `time` in UTC. Re-running the same operation overwrites the same key.

## 2. Read

### In the pipeline

- **Silver** (`silver_transform`) reads the snapshot for its own `op_id` through `read_snapshot`, which takes the date from the bronze index. It reads only the 9 columns it needs and filters `market_hash_name` to tracked items, so only the row groups whose name range can match get decoded. A snapshot with no Parquet file fails the operation; the JSON is not read.
- **Item master** (`market_csgo_item_master`) reads `market_hash_name` and `type` from the newest snapshot (`latest_bronze_parquet`, by S3 LastModified), or from `source_op_id` if given. That is why it runs after the listing-details job.

### Looking up history yourself

DuckDB, with AWS credentials for the bucket:

```sql
SELECT snapshot_date, price / 1000.0 AS price_usd, "float", paintseed, stamp
FROM read_parquet(
    's3://skinsense-raw-data-dev/market_csgo/item_listing_details_parquet/*/*.parquet',
    hive_partitioning = true, union_by_name = true)
WHERE market_hash_name = 'AK-47 | Redline (Field-Tested)'
ORDER BY snapshot_date;
```

Narrow the path to one `snapshot_date=...` folder to read a single day. In Python (needs pyarrow):

```python
from datetime import date
from chalicelib.storage.bronze_parquet import get_bronze_parquet, latest_bronze_parquet

snap = latest_bronze_parquet('market_csgo', 'item_listing_details')
table = get_bronze_parquet('market_csgo', 'item_listing_details', snap.op_id, snap.snapshot_date,
                           columns=['market_hash_name', 'price', 'float'],
                           filters=[('market_hash_name', '=', 'AK-47 | Redline (Field-Tested)')])
```

## Memory

The consumer Lambda has 2048 MB and a 900 s timeout (`backend/.chalice/config.json`). This job is the reason for both: it is the only one that holds a whole export at once.

| What is in memory | When | Size |
|---|---|---|
| One chunk's parsed JSON | step 2, one chunk at a time | about 10,000 rows; the whole export parsed would be about 300 MB, but only one chunk is held |
| Python value lists while converting a chunk | step 2 | one chunk's worth, freed column by column as each becomes an Arrow array |
| Arrow tables for every chunk | from step 2 until the upload | about 0.4 GB for 1.3M rows, the largest item |
| Sort indices | step 4 | one int64 per row, about 10 MB |
| One sorted row group | step 4, one at a time | 50,000 rows |
| The finished Parquet file | step 4 to upload | the whole compressed file, held twice: in the write buffer and as the bytes copy passed to S3 |
| The downloaded Parquet file | silver and item master reads | the whole file: row-group skipping saves decoding, not downloading |

If the export grows a lot, the Arrow tables and the two copies of the file are what will hit the limit first. The levers, in order: raise `lambda_memory_size` for the consumer in both stages; write the file in parts with a multipart upload instead of one buffer; read with ranged S3 requests so silver only downloads the row groups it needs.

`tests/test_chalice_config.py` checks that every Lambda setting uses a key Chalice actually reads, since Chalice silently ignores unknown ones.
