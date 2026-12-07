"""
S3-backed bronze-layer storage for raw marketplace API responses.

Most bronze-load jobs write exactly one gzipped JSON object:

    s3://<S3_BRONZE_BUCKET>/<datasource>/<endpoint>/<job_id>.json.gz

e.g. ``s3://skinsense-raw-data-dev/csfloat/listing_detail/<job_id>.json.gz``

Endpoints whose payload is naturally a set of files (e.g. market.csgo.com's
full-export chunks) write a multi-object job instead, one gzipped JSON file
per API file under a per-job prefix:

    s3://<S3_BRONZE_BUCKET>/<datasource>/<endpoint>/<job_id>/<filename>.json.gz

``job_id`` is always the ``job_log_details.job_id`` of the bronze-load job
that fetched the data, so a silver row's ``ins_job_id`` points back to the
exact bronze objects the row was first built from.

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


def bronze_file_key(datasource: str, endpoint: str, job_id: str, filename: str) -> str:
    """
    Builds the S3 key for one file of a multi-object bronze job.

    Multi-object bronze jobs (e.g. market.csgo.com's full-export chunks)
    store several files under a per-job prefix instead of one object:

        <datasource>/<endpoint>/<job_id>/<filename>.json.gz

    Args:
        datasource (str): Datasource slug, e.g. 'market_csgo'.
        endpoint (str): Endpoint slug, e.g. 'full_export'.
        job_id (str): The bronze-load job's job_log_details.job_id.
        filename (str): File slug within the job, e.g. the chunk name
            ('17961602224942') or 'index'. A trailing '.json' is stripped
            so callers can pass chunk names verbatim from the API index.

    Returns:
        str: Key in the form '<datasource>/<endpoint>/<job_id>/<filename>.json.gz'.
    """
    filename = filename.strip('/').removesuffix('.json')
    return f"{datasource.strip('/')}/{endpoint.strip('/')}/{job_id.strip('/')}/{filename}.json.gz"


def bronze_job_prefix(datasource: str, endpoint: str, job_id: str) -> str:
    """
    Builds the S3 key prefix shared by all files of a multi-object bronze job.
    """
    return f"{datasource.strip('/')}/{endpoint.strip('/')}/{job_id.strip('/')}"


def _put_bronze_object(bucket: str, key: str, payload) -> str:
    body = gzip.compress(json.dumps(payload).encode("utf-8"))
    boto3.client("s3").put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="application/json",
        ContentEncoding="gzip",
    )
    return f"s3://{bucket}/{key}"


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
    return _put_bronze_object(bucket, key, payload)


def put_bronze_file(datasource: str, endpoint: str, job_id: str, filename: str, payload) -> str:
    """
    Uploads one file of a multi-object bronze job as gzipped JSON.

    Companion to ``put_bronze`` for endpoints whose payload is naturally a
    set of files (e.g. market.csgo.com full-export chunks): each file is
    stored verbatim under ``<datasource>/<endpoint>/<job_id>/<filename>.json.gz``
    (see ``bronze_file_key``). Re-putting the same key overwrites the object
    in place, so SQS retries are safe (idempotent).

    Args:
        datasource (str): Datasource slug, e.g. 'market_csgo'.
        endpoint (str): Endpoint slug, e.g. 'full_export'.
        job_id (str): The bronze-load job's job_log_details.job_id.
        filename (str): File slug within the job (e.g. chunk name or
            'index'). A trailing '.json' is stripped.
        payload (dict | list): The parsed API response to persist.

    Returns:
        str: The full object URI,
        's3://<bucket>/<datasource>/<endpoint>/<job_id>/<filename>.json.gz'.

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    bucket = get_s3_bronze_bucket()
    key = bronze_file_key(datasource, endpoint, job_id, filename)
    return _put_bronze_object(bucket, key, payload)


def list_bronze_files(datasource: str, endpoint: str, job_id: str) -> list[str]:
    """
    Lists the object keys of every file in a multi-object bronze job.

    Companion to ``put_bronze_file``: returns the S3 keys (not full URIs)
    under ``<datasource>/<endpoint>/<job_id>/``, sorted lexically. Each key
    can be read with ``get_bronze``.

    Args:
        datasource (str): Datasource slug, e.g. 'market_csgo'.
        endpoint (str): Endpoint slug, e.g. 'full_export'.
        job_id (str): The bronze-load job's job_log_details.job_id.

    Returns:
        list[str]: Sorted object keys under the job prefix. Empty if the
        job wrote no files.

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    return list_bronze_prefix(bronze_job_prefix(datasource, endpoint, job_id))


def list_bronze_prefix(uri_or_prefix: str) -> list[str]:
    """
    Lists the object keys under a bronze prefix.

    Accepts either a full 's3://<bucket>/<prefix>' URI (as returned by
    ``put_bronze_file``'s job prefix, with or without a trailing slash) or a
    bare key prefix resolved against S3_BRONZE_BUCKET. Sorted lexically.
    Lets a silver re-run enumerate any bronze job's files from its URI,
    regardless of which job originally wrote them.

    Args:
        uri_or_prefix (str): 's3://<bucket>/<prefix>' or '<prefix>'.

    Returns:
        list[str]: Sorted object keys under the prefix. Empty if none exist.

    Raises:
        ValueError: If a full URI has no key component, or S3_BRONZE_BUCKET
        is not configured.
    """
    bucket = get_s3_bronze_bucket()
    prefix = uri_or_prefix
    if prefix.startswith("s3://"):
        parts = prefix[len("s3://"):].split("/", 1)
        if len(parts) != 2 or not parts[1]:
            raise ValueError(f"Invalid S3 bronze URI (no key): {uri_or_prefix!r}")
        bucket, prefix = parts
    prefix = prefix.strip("/") + "/"

    keys: list[str] = []
    paginator = boto3.client("s3").get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        keys.extend(obj["Key"] for obj in page.get("Contents", []))
    return sorted(keys)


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
