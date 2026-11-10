"""
S3-backed bronze-layer storage for raw marketplace API responses.

Every bronze-load job writes exactly one gzipped JSON object:

    s3://<S3_BRONZE_BUCKET>/<datasource>/<endpoint>/<job_id>.json.gz

e.g. ``s3://skinsense-raw-data-dev/csfloat/listing_detail/<job_id>.json.gz``

``job_id`` is always the ``job_log_details.job_id`` of the bronze-load job
that fetched the data, so a silver row's ``ins_job_id`` points back to the
exact bronze object the row was first built from.

The helpers are marketplace-agnostic: a new datasource only needs its own
``<datasource>`` and ``<endpoint>`` strings (e.g. ``skinport``/``sales_history``).
Writes are idempotent — re-putting the same key safely overwrites the object,
which keeps SQS retries harmless.
"""
from __future__ import annotations

import gzip
import json

import boto3

from chalicelib.utils.config import get_s3_bronze_bucket


def bronze_key(datasource: str, endpoint: str, job_id: str) -> str:
    """
    Builds the S3 key for a bronze object.

    Args:
        datasource (str): Datasource slug, e.g. 'csfloat'.
        endpoint (str): Endpoint slug, e.g. 'listing_detail'.
        job_id (str): The bronze-load job's job_log_details.job_id.

    Returns:
        str: Key in the form '<datasource>/<endpoint>/<job_id>.json.gz'.
    """
    return f"{datasource.strip('/')}/{endpoint.strip('/')}/{job_id}.json.gz"


def put_bronze(datasource: str, endpoint: str, job_id: str, payload) -> str:
    """
    Uploads a raw API payload to the bronze bucket as gzipped JSON.

    Serializes ``payload`` to JSON, gzips it, and stores it under
    ``<datasource>/<endpoint>/<job_id>.json.gz`` with
    ``ContentType=application/json`` and ``ContentEncoding=gzip``.
    Re-putting the same key overwrites the object in place, so SQS retries
    are safe (idempotent).

    Args:
        datasource (str): Datasource slug, e.g. 'csfloat'.
        endpoint (str): Endpoint slug, e.g. 'listing_detail'.
        job_id (str): The bronze-load job's job_log_details.job_id. Reused
            verbatim; no ID is generated here.
        payload (dict | list): The parsed API response to persist.

    Returns:
        str: The full object URI, 's3://<bucket>/<datasource>/<endpoint>/<job_id>.json.gz'.

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    bucket = get_s3_bronze_bucket()
    key = bronze_key(datasource, endpoint, job_id)
    body = gzip.compress(json.dumps(payload).encode("utf-8"))
    boto3.client("s3").put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="application/json",
        ContentEncoding="gzip",
    )
    return f"s3://{bucket}/{key}"


def get_bronze(uri_or_key: str) -> dict | list:
    """
    Downloads, decompresses, and parses a bronze object.

    Args:
        uri_or_key (str): Either a full 's3://<bucket>/<key>' URI (as
            returned by ``put_bronze``) or a bare object key. A full URI may
            name any bucket; a bare key is resolved against S3_BRONZE_BUCKET.

    Returns:
        dict | list: The parsed JSON payload originally passed to ``put_bronze``.

    Raises:
        ValueError: If a full URI has no key component, or S3_BRONZE_BUCKET
            is not configured.
    """
    bucket = get_s3_bronze_bucket()
    key = uri_or_key
    if key.startswith("s3://"):
        parts = key[len("s3://"):].split("/", 1)
        if len(parts) != 2 or not parts[1]:
            raise ValueError(f"Invalid S3 bronze URI (no key): {uri_or_key!r}")
        bucket, key = parts
    obj = boto3.client("s3").get_object(Bucket=bucket, Key=key)
    return json.loads(gzip.decompress(obj["Body"].read()))
