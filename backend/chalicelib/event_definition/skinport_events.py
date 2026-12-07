from chalicelib.connectors.skinport.client import test_connection
import logging

logger = logging.getLogger('chalice')


def run_test_connection(event_logger):
    """
    Check function for the 'skinport_test_connection' style pipelines:
    tests the SkinPort API connection in one 'check' job and raises when it
    fails, so the failing connector is recorded as a Failed job (and event).
    """
    logger.info(f"Running SkinPort API connection test... event: {event_logger.event_id}")

    with event_logger.job(stage='check', action='Testing SkinPort Connection'):
        result = test_connection()
        if result.get("status") != "success":
            raise RuntimeError(f"Connection test failed: {result.get('message', result)}")

    logger.info(f"Connection Test Result: {result}")
    return result
