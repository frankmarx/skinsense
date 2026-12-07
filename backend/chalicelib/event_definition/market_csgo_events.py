from chalicelib.connectors.market_csgo.client import test_connection
import logging

logger = logging.getLogger('chalice')


def run_test_connection(event_logger):
    """
    Check function for the 'market_csgo_test_connection' pipeline: tests
    the market.csgo.com API connection in one 'check' job and raises when
    it fails, so the failing connector is recorded as a Failed job (and
    event).
    """
    logger.info(f"Running market.csgo.com API connection test... event: {event_logger.event_id}")

    with event_logger.job(stage='check', action='Testing market.csgo.com Connection'):
        result = test_connection()
        if result.get("status") != "success":
            raise RuntimeError(f"Connection test failed: {result.get('message', result)}")

    logger.info(f"Connection Test Result: {result}")
    return result
