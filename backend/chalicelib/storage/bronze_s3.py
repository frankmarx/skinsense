"""
S3-backed bronze-layer storage for raw marketplace API responses.

Most bronze-load operations write exactly one gzipped JSON object:

    s3://<S3_BRONZE_BUCKET>/<datasource>/<feed>/<op_id>.json.gz

e.g. ``s3://skinsense-raw-data-dev/csfloat/item_listing_details/<op_id>.json.gz``

Endpoints whose payload is naturally a set of files (e.g. market.csgo.com's
full-export chunks) write a multi-object operation instead, one gzipped JSON file
per API file under a per-operation prefix:

    s3://<S3_BRONZE_BUCKET>/<datasource>/<feed>/<op_id>/<filename>.json.gz

``op_id`` is always the ``operation_log_details.op_id`` of the bronze-load operation
that fetched the data, so a silver row's ``ins_op_id`` points back to the
exact bronze objects the row was first built from.

The helpers are marketplace-agnostic: a new datasource only needs its own
``<datasource>`` and ``<feed>`` strings (e.g. ``skinport``/``item_sales_history``).
Writes are idempotent — re-putting the same key safely overwrites the object,
which keeps SQS retries harmless.
"""
from __future__ import annotations

import gzip
import json
import logging

import boto3

from chalicelib.utils.config import get_s3_bronze_bucket

logger = logging.getLogger('chalice')


def bronze_key(datasource: str, feed: str, op_id: str) -> str:
    """
    Builds the S3 key for a bronze object.

    Args:
        datasource (str): Datasource slug, e.g. 'csfloat'.
        feed (str): Feed name, e.g. 'item_listing_details'.
        op_id (str): The bronze-load operation's operation_log_details.op_id.

    Returns:
        str: Key in the form '<datasource>/<feed>/<op_id>.json.gz'.
    """
    return f"{datasource.strip('/')}/{feed.strip('/')}/{op_id}.json.gz"


def bronze_file_key(datasource: str, feed: str, op_id: str, filename: str) -> str:
    """
    Builds the S3 key for one file of a multi-object bronze operation.

    Multi-object bronze operations (e.g. market.csgo.com's full-export chunks)
    store several files under a per-operation prefix instead of one object:

        <datasource>/<feed>/<op_id>/<filename>.json.gz

    Args:
        datasource (str): Datasource slug, e.g. 'market_csgo'.
        feed (str): Feed name, e.g. 'item_listing_details'.
        op_id (str): The bronze-load operation's operation_log_details.op_id.
        filename (str): File slug within the operation, e.g. the chunk name
            ('17961602224942') or 'index'. A trailing '.json' is stripped
            so callers can pass chunk names verbatim from the API index.

    Returns:
        str: Key in the form '<datasource>/<feed>/<op_id>/<filename>.json.gz'.
    """
    filename = filename.strip('/').removesuffix('.json')
    return f"{datasource.strip('/')}/{feed.strip('/')}/{op_id.strip('/')}/{filename}.json.gz"


def bronze_op_prefix(datasource: str, feed: str, op_id: str) -> str:
    """
    Builds the S3 key prefix shared by all files of a multi-object bronze operation.
    """
    return f"{datasource.strip('/')}/{feed.strip('/')}/{op_id.strip('/')}"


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


def put_bronze(datasource: str, feed: str, op_id: str, payload) -> str:
    """
    Uploads a raw API payload to the bronze bucket as gzipped JSON.

    Serializes ``payload`` to JSON, gzips it, and stores it under
    ``<datasource>/<feed>/<op_id>.json.gz`` with
    ``ContentType=application/json`` and ``ContentEncoding=gzip``.
    Re-putting the same key overwrites the object in place, so SQS retries
    are safe (idempotent).

    Args:
        datasource (str): Datasource slug, e.g. 'csfloat'.
        feed (str): Feed name, e.g. 'item_listing_details'.
        op_id (str): The bronze-load operation's operation_log_details.op_id. Reused
            verbatim; no ID is generated here.
        payload (dict | list): The parsed API response to persist.

    Returns:
        str: The full object URI, 's3://<bucket>/<datasource>/<feed>/<op_id>.json.gz'.

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    bucket = get_s3_bronze_bucket()
    key = bronze_key(datasource, feed, op_id)
    return _put_bronze_object(bucket, key, payload)


def put_bronze_file(datasource: str, feed: str, op_id: str, filename: str, payload) -> str:
    """
    Uploads one file of a multi-object bronze operation as gzipped JSON.

    Companion to ``put_bronze`` for feeds whose payload is naturally a
    set of files (e.g. market.csgo.com full-export chunks): each file is
    stored verbatim under ``<datasource>/<feed>/<op_id>/<filename>.json.gz``
    (see ``bronze_file_key``). Re-putting the same key overwrites the object
    in place, so SQS retries are safe (idempotent).

    Args:
        datasource (str): Datasource slug, e.g. 'market_csgo'.
        feed (str): Feed name, e.g. 'item_listing_details'.
        op_id (str): The bronze-load operation's operation_log_details.op_id.
        filename (str): File slug within the operation (e.g. chunk name or
            'index'). A trailing '.json' is stripped.
        payload (dict | list): The parsed API response to persist.

    Returns:
        str: The full object URI,
        's3://<bucket>/<datasource>/<feed>/<op_id>/<filename>.json.gz'.

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    bucket = get_s3_bronze_bucket()
    key = bronze_file_key(datasource, feed, op_id, filename)
    return _put_bronze_object(bucket, key, payload)


def list_bronze_files(datasource: str, feed: str, op_id: str) -> list[str]:
    """
    Lists the object keys of every file in a multi-object bronze operation.

    Companion to ``put_bronze_file``: returns the S3 keys (not full URIs)
    under ``<datasource>/<feed>/<op_id>/``, sorted lexically. Each key
    can be read with ``get_bronze``.

    Args:
        datasource (str): Datasource slug, e.g. 'market_csgo'.
        feed (str): Feed name, e.g. 'item_listing_details'.
        op_id (str): The bronze-load operation's operation_log_details.op_id.

    Returns:
        list[str]: Sorted object keys under the operation prefix. Empty if the
        operation wrote no files.

    Raises:
        ValueError: If S3_BRONZE_BUCKET is not configured.
    """
    return list_bronze_prefix(bronze_op_prefix(datasource, feed, op_id))


def list_bronze_prefix(uri_or_prefix: str) -> list[str]:
    """
    Lists the object keys under a bronze prefix.

    Accepts either a full 's3://<bucket>/<prefix>' URI (as returned by
    ``put_bronze_file``'s operation prefix, with or without a trailing slash) or a
    bare key prefix resolved against S3_BRONZE_BUCKET. Sorted lexically.
    Lets a silver re-run enumerate any bronze operation's files from its URI,
    regardless of which operation originally wrote them.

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
    logger.info(f"Reading bronze data from S3: s3://{bucket}/{key}.")
    obj = boto3.client("s3").get_object(Bucket=bucket, Key=key)
    return json.loads(gzip.decompress(obj["Body"].read()))
