import boto3
import pytest

from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

JOB_ID = "11111111-1111-1111-1111-111111111111"


def test_bronze_key_format():
    """Keys follow <datasource>/<endpoint>/<job_id>.json.gz."""
    key = bronze_key("csfloat", "listing_detail", JOB_ID)
    assert key == f"csfloat/listing_detail/{JOB_ID}.json.gz"


def test_put_bronze_round_trip_and_object_metadata(mock_s3):
    """put_bronze returns the s3:// URI, stores gzipped JSON with the right
    metadata, and get_bronze (URI or bare key) returns the payload unchanged."""
    payload = [
        {"id": "1", "price": 125000, "item": {"market_hash_name": "AK-47 | Redline (Field-Tested)"}},
        {"id": "2", "price": 650000, "item": {"market_hash_name": "AWP | Asiimov (Field-Tested)"}},
    ]
    uri = put_bronze("csfloat", "listing_detail", JOB_ID, payload)

    assert uri == f"s3://{mock_s3}/csfloat/listing_detail/{JOB_ID}.json.gz"

    head = boto3.client("s3").head_object(
        Bucket=mock_s3, Key=f"csfloat/listing_detail/{JOB_ID}.json.gz"
    )
    assert head["ContentType"] == "application/json"
    assert head["ContentEncoding"] == "gzip"

    assert get_bronze(uri) == payload
    assert get_bronze(f"csfloat/listing_detail/{JOB_ID}.json.gz") == payload


def test_put_bronze_is_idempotent_overwrite(mock_s3):
    """Re-putting the same key (SQS retry) overwrites in place: exactly one
    object remains and reads return the latest payload."""
    put_bronze("csfloat", "listing_detail", JOB_ID, [{"id": "1"}])
    put_bronze("csfloat", "listing_detail", JOB_ID, [{"id": "2"}])

    s3 = boto3.client("s3")
    listing = s3.list_objects_v2(Bucket=mock_s3, Prefix="csfloat/listing_detail/")
    assert listing["KeyCount"] == 1
    assert get_bronze(f"csfloat/listing_detail/{JOB_ID}.json.gz") == [{"id": "2"}]


def test_get_bronze_invalid_uri_raises(mock_s3):
    """A full URI without a key component is rejected clearly."""
    with pytest.raises(ValueError, match="Invalid S3 bronze URI"):
        get_bronze("s3://bucket-without-key")


def test_missing_bucket_config_raises(monkeypatch):
    """An empty S3_BRONZE_BUCKET fails loudly on first use, with no fallback."""
    monkeypatch.delenv("S3_BRONZE_BUCKET", raising=False)
    with pytest.raises(ValueError, match="S3_BRONZE_BUCKET"):
        put_bronze("csfloat", "listing_detail", JOB_ID, [])
    with pytest.raises(ValueError, match="S3_BRONZE_BUCKET"):
        get_bronze(f"csfloat/listing_detail/{JOB_ID}.json.gz")
