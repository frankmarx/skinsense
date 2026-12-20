"""
Skinport aggregated sales history into bronze. Bronze layout:
docs/flows/pipeline-run.md.

Silver (item_day_sale) is not implemented yet: ``silver_transform`` raises
NotImplementedError, so the runner fails the silver operation (and
therefore the job) until the transform lands. The bronze objects already
carry everything needed to backfill it.
"""
from chalicelib.connectors.skinport.client import get_sales_history
from chalicelib.datasources import SKINPORT
from chalicelib.etl.feed_etl import FeedETL


class SkinportSalesHistoryETL(FeedETL):
    """Skinport sales history -> bronze (no silver yet)."""

    datasource = SKINPORT
    feed = 'item_sales_history'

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

    def silver_transform(self, op_id: str, **params) -> int:
        """
        Not implemented yet: silver (item_day_sale) for SkinPort sales
        history is a planned follow-up. Raising here fails the
        silver_transform operation and the job, which is the truthful state
        until the transform lands; the bronze objects written by the same
        job already carry the raw data needed to backfill silver rows.
        """
        raise NotImplementedError(
            "SkinPort sales history silver transform is not implemented yet"
        )
