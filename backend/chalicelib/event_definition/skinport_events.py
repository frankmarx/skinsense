from chalicelib.connectors.skinport.client import test_connection
from chalicelib.loaders.skinport.load_sales_history import SkinportSalesHistoryLoader
import logging

logger = logging.getLogger('chalice')

def run_sales_history(event_logger):
    """
    Extracts the SkinPort sales history and stores the raw response in the
    S3 bronze layer. Silver is not implemented yet (bronze-only pipeline).
    """
    logger.info(f"Fetching SkinPort sales history... event: {event_logger.event_id}")
    loader = SkinportSalesHistoryLoader(datasource_id="2")

    with event_logger.job(action='Extracting Sales History'):
        raw_data = loader.extract()

    with event_logger.job(action='Loading Bronze') as load_job_id:
        bronze_uri = loader.bronze_load(raw_data, job_id=load_job_id)

    logger.info(f"Sales History Result: bronze object at {bronze_uri}")
    return {"status": "success", "bronze_uri": bronze_uri, "processed_items": len(raw_data)}


def run_test_connection(event_logger):
    logger.info(f"Running SkinPort API connection test... event: {event_logger.event_id}")

    with event_logger.job(action='Testing SkinPort Connection'):
        result = test_connection()
        if result.get("status") != "success":
            raise RuntimeError(f"Connection test failed: {result.get('message', result)}")

    logger.info(f"Connection Test Result: {result}")
    return result
