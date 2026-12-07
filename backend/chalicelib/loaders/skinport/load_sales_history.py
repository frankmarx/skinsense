"""
Skinport sales-history pipeline: extract the aggregated sales history from
the SkinPort API and persist the raw response to the S3 bronze layer.

Bronze is one gzipped JSON object per job at
``skinport/sales_history/<job_id>.json.gz`` (see
chalicelib.storage.bronze_s3), where ``<job_id>`` is the bronze_load job's
job_log_details.job_id.

Silver (item_day_sale) is not implemented yet: ``silver_transform`` raises
NotImplementedError, so the generic feed runner fails the silver job (and
therefore the event) until the transform lands. The bronze objects already
carry everything needed to backfill it.
"""
from chalicelib.connectors.skinport.client import get_sales_history
from chalicelib.loaders.feed_loader import FeedLoader
from chalicelib.storage.bronze_s3 import put_bronze

DATASOURCE = 'skinport'
ENDPOINT = 'sales_history'


class SkinportSalesHistoryLoader(FeedLoader):
    """Extract -> S3 bronze pipeline for SkinPort sales history (no silver yet)."""

    def extract(self) -> list[dict]:
        """
        Fetches the aggregated sales history for every item from SkinPort.
        Returns the raw API records (list of dicts) exactly as the API
        returned them.
        """
        self.log("Extracting sales history from SkinPort")
        raw_history = get_sales_history()
        self.log(f"Extracted {len(raw_history)} sales history record(s)")
        return raw_history

    def bronze_load(self, raw_data: list[dict], job_id: str) -> int:
        """
        Writes the raw extract to the S3 bronze layer for this job.

        The payload is stored verbatim (gzipped JSON) at
        ``skinport/sales_history/<job_id>.json.gz``; re-running the same job
        overwrites the same key, so SQS retries are idempotent.

        Returns:
            int: The number of raw records written to bronze.
        """
        self.log(f"Writing {len(raw_data)} raw record(s) to bronze S3 for job {job_id}")
        bronze_uri = put_bronze(DATASOURCE, ENDPOINT, job_id, raw_data)
        self.log(f"Bronze object written: {bronze_uri}")
        return len(raw_data)

    def silver_transform(self, job_id: str, **params) -> int:
        """
        Not implemented yet: silver (item_day_sale) for SkinPort sales
        history is a planned follow-up. Raising here fails the
        silver_transform job and the event, which is the truthful state
        until the transform lands; the bronze objects written by the same
        event already carry the raw data needed to backfill silver rows.
        """
        raise NotImplementedError(
            "SkinPort sales history silver transform is not implemented yet"
        )
