import boto3
import pytest

from chalicelib.storage.bronze_s3 import (
    bronze_file_key,
    bronze_op_prefix,
    bronze_key,
    get_bronze,
    list_bronze_files,
    list_bronze_prefix,
    put_bronze,
    put_bronze_file,
)

JOB_ID = "11111111-1111-1111-1111-111111111111"
FILE_JOB_ID = "22222222-2222-2222-2222-222222222222"


def test_bronze_key_format():
    """Keys follow <datasource>/<feed>/<op_id>.json.gz."""
    key = bronze_key("csfloat", "item_listing_details", JOB_ID)
    assert key == f"csfloat/item_listing_details/{JOB_ID}.json.gz"


def test_put_bronze_round_trip_and_object_metadata(mock_s3):
    """put_bronze returns the s3:// URI, stores gzipped JSON with the right
    metadata, and get_bronze (URI or bare key) returns the payload unchanged."""
    payload = [
        {"id": "1", "price": 125000, "item": {"market_hash_name": "AK-47 | Redline (Field-Tested)"}},
        {"id": "2", "price": 650000, "item": {"market_hash_name": "AWP | Asiimov (Field-Tested)"}},
    ]
    uri = put_bronze("csfloat", "item_listing_details", JOB_ID, payload)

    assert uri == f"s3://{mock_s3}/csfloat/item_listing_details/{JOB_ID}.json.gz"

    head = boto3.client("s3").head_object(
        Bucket=mock_s3, Key=f"csfloat/item_listing_details/{JOB_ID}.json.gz"
    )
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"

    assert get_bronze(uri) == payload
    assert get_bronze(f"csfloat/item_listing_details/{JOB_ID}.json.gz") == payload


def test_put_bronze_is_idempotent_overwrite(mock_s3):
    """Re-putting the same key (SQS retry) overwrites in place: exactly one
    object remains and reads return the latest payload."""
    put_bronze("csfloat", "item_listing_details", JOB_ID, [{"id": "1"}])
    put_bronze("csfloat", "item_listing_details", JOB_ID, [{"id": "2"}])

    s3 = boto3.client("s3")
    listing = s3.list_objects_v2(Bucket=mock_s3, Prefix="csfloat/item_listing_details/")
    assert listing["KeyCount"] == 1
    assert get_bronze(f"csfloat/item_listing_details/{JOB_ID}.json.gz") == [{"id": "2"}]


def test_get_bronze_invalid_uri_raises(mock_s3):
    """A full URI without a key component is rejected clearly."""
    with pytest.raises(ValueError, match="Invalid S3 bronze URI"):
        get_bronze("s3://bucket-without-key")


def test_missing_bucket_config_raises(monkeypatch):
    """An empty S3_BRONZE_BUCKET fails loudly on first use, with no fallback."""
    monkeypatch.delenv("S3_BRONZE_BUCKET", raising=False)
    with pytest.raises(ValueError, match="S3_BRONZE_BUCKET"):
        put_bronze("csfloat", "item_listing_details", JOB_ID, [])
    with pytest.raises(ValueError, match="S3_BRONZE_BUCKET"):
        get_bronze(f"csfloat/item_listing_details/{JOB_ID}.json.gz")


def test_bronze_file_key_format():
    """File keys follow <datasource>/<feed>/<op_id>/<filename>.json.gz,
    with a trailing '.json' stripped from the filename."""
    assert bronze_file_key("market_csgo", "item_listing_details", JOB_ID, "17961602224942") == \
        f"market_csgo/item_listing_details/{JOB_ID}/17961602224942.json.gz"
    assert bronze_file_key("market_csgo", "item_listing_details", JOB_ID, "index.json") == \
        f"market_csgo/item_listing_details/{JOB_ID}/index.json.gz"
    assert bronze_op_prefix("market_csgo", "item_listing_details", JOB_ID) == \
        f"market_csgo/item_listing_details/{JOB_ID}"


def test_put_bronze_file_round_trip_and_list(mock_s3):
    """put_bronze_file stores one gzipped JSON object per API file under the
    operation prefix; list_bronze_files enumerates them; get_bronze reads each back."""
    index_payload = {"success": True, "format": ["price"], "items": ["c1.json", "c2.json"]}
    chunk_payloads = {
        "c1.json": [[61, 485802264]],
        "c2.json": [[26935, 485802265]],
    }

    index_uri = put_bronze_file("market_csgo", "item_listing_details", FILE_JOB_ID, "index", index_payload)
    for chunk_name, payload in chunk_payloads.items():
        put_bronze_file("market_csgo", "item_listing_details", FILE_JOB_ID, chunk_name, payload)

    assert index_uri == f"s3://{mock_s3}/market_csgo/item_listing_details/{FILE_JOB_ID}/index.json.gz"

    keys = list_bronze_files("market_csgo", "item_listing_details", FILE_JOB_ID)
    assert keys == [
        f"market_csgo/item_listing_details/{FILE_JOB_ID}/c1.json.gz",
        f"market_csgo/item_listing_details/{FILE_JOB_ID}/c2.json.gz",
        f"market_csgo/item_listing_details/{FILE_JOB_ID}/index.json.gz",
    ]

    head = boto3.client("s3").head_object(Bucket=mock_s3, Key=keys[0])
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"

    assert get_bronze(keys[2]) == index_payload
    assert get_bronze(keys[0]) == chunk_payloads["c1.json"]
    assert get_bronze(keys[1]) == chunk_payloads["c2.json"]


def test_put_bronze_file_is_idempotent_overwrite(mock_s3):
    """Re-putting the same file key (SQS retry) overwrites in place: exactly
    one object remains under the filename and reads return the latest payload."""
    put_bronze_file("market_csgo", "item_listing_details", FILE_JOB_ID, "c1.json", [[1]])
    put_bronze_file("market_csgo", "item_listing_details", FILE_JOB_ID, "c1.json", [[2]])

    keys = list_bronze_files("market_csgo", "item_listing_details", FILE_JOB_ID)
    assert keys == [f"market_csgo/item_listing_details/{FILE_JOB_ID}/c1.json.gz"]
    assert get_bronze(keys[0]) == [[2]]


def test_list_bronze_files_empty_for_unknown_job(mock_s3):
    """An operation that wrote no files lists nothing."""
    assert list_bronze_files("market_csgo", "item_listing_details", "99999999-9999-9999-9999-999999999999") == []


def test_list_bronze_prefix_accepts_uri_or_bare_prefix(mock_s3):
    """list_bronze_prefix enumerates the same keys from a full s3:// URI
    (with or without trailing slash) or a bare key prefix — the re-run path
    silver uses to read another operation's bronze files."""
    put_bronze_file("market_csgo", "item_listing_details", FILE_JOB_ID, "c1.json", [[1]])
    put_bronze_file("market_csgo", "item_listing_details", FILE_JOB_ID, "index", {"items": ["c1.json"]})

    expected = [
        f"market_csgo/item_listing_details/{FILE_JOB_ID}/c1.json.gz",
        f"market_csgo/item_listing_details/{FILE_JOB_ID}/index.json.gz",
    ]
    assert list_bronze_prefix(f"s3://{mock_s3}/market_csgo/item_listing_details/{FILE_JOB_ID}") == expected
    assert list_bronze_prefix(f"s3://{mock_s3}/market_csgo/item_listing_details/{FILE_JOB_ID}/") == expected
    assert list_bronze_prefix(f"market_csgo/item_listing_details/{FILE_JOB_ID}") == expected
