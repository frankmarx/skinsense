import json
import logging
import time
import requests
from chalicelib.connectors import REQUEST_TIMEOUT
from typing import List, Optional
from chalicelib.utils.config import get_csfloat_api_key

logger = logging.getLogger('chalice')

# Configuration
CSFLOAT_BASE_URL = "https://csfloat.com/api/v1"
CSFLOAT_LISTINGS_URL = f"{CSFLOAT_BASE_URL}/listings"
CSFLOAT_PRICE_LIST_URL = f"{CSFLOAT_LISTINGS_URL}/price-list"

# Retry/backoff behavior for CSFloat's per-route rate limits (/listings: 200
# requests per hour, a fixed window opened by the first call; one page is one
# request; measured with dev-scripts/probe_csfloat.py, see
# docs/integrations/csfloat.md). Every response carries
# X-RateLimit-Limit/Remaining/Reset; 429 means wait for the reset. Waits are
# capped so an exhausted window fails the job quickly for an SQS retry rather
# than stalling inside the Lambda timeout.
MAX_RATE_LIMIT_RETRIES = 5
MAX_RATE_LIMIT_WAIT_SECONDS = 60.0


def _get_with_rate_limit(url: str, params: Optional[dict], headers: dict) -> dict:
    """
    GETs a CSFloat URL, honoring the X-RateLimit headers on 429 responses:
    sleeps until the reset timestamp (capped) and retries. Raises (no
    swallowing) once retries are exhausted, so job logging records truthful
    statuses and SQS can retry the whole job in a fresh rate-limit window.
    """
    for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
        response = requests.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429 and attempt < MAX_RATE_LIMIT_RETRIES:
            reset_raw = response.headers.get("X-RateLimit-Reset", "")
            try:
                reset_ts = float(reset_raw)
                # Reset is a unix timestamp; guard against millisecond values.
                if reset_ts > 1e12:
                    reset_ts /= 1000.0
                wait = min(max(reset_ts - time.time(), 1.0), MAX_RATE_LIMIT_WAIT_SECONDS)
            except ValueError:
                wait = 2.0 ** attempt
            logger.warning(f"Rate limited by CSFloat; sleeping {wait:.1f}s (attempt {attempt + 1})")
            time.sleep(wait)
            continue
        response.raise_for_status()
        return response.json()
    response.raise_for_status()
    return response.json()

def fetch_endpoint(endpoint: str, params: Optional[dict] = None) -> dict:
    """
    Makes a GET request to an arbitrary CSFloat API endpoint and prints the JSON response.
    `endpoint` is a path relative to the CSFloat API base, e.g. "listings" or "listings/price-list".
    """
    api_key = get_csfloat_api_key()
    if not api_key:
        raise ValueError("CSFLOAT_API_KEY environment variable or secret is not set.")

    url = f"{CSFLOAT_BASE_URL}/{endpoint.lstrip('/')}"
    headers = {
        "Authorization": api_key,
        "User-Agent": "Skinsense-Price-Aggregator/1.0"
    }

    response = requests.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    data = response.json()
    print(json.dumps(data, indent=2))
    return data

def get_item_listings() -> List[dict]:
    """
    Retrieves the global price list for items from CSFloat.
    Returns the raw parsed API records (list of dicts), unmodified, so the
    bronze layer can store the original API response. No parsing or object
    construction happens here.
    """
    api_key = get_csfloat_api_key()
    if not api_key:
        raise ValueError("CSFLOAT_API_KEY environment variable or secret is not set.")

    headers = {
        "Authorization": api_key,
        "User-Agent": "Skinsense-Price-Aggregator/1.0"
    }

    try:
        response = requests.get(CSFLOAT_PRICE_LIST_URL, headers=headers, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        data = response.json()

        # The price-list endpoint returns a list of items directly
        # or a dictionary containing the list in a key.
        return data if isinstance(data, list) else data.get("items", [])
    except Exception as e:
        logger.error(f"Error fetching price list from CSFloat: {e}")
        return []

def get_item_listing_details(market_hash_name: str) -> List[dict]:
    """
    Retrieves every active listing for a specific item from CSFloat.
    Returns the raw parsed API records (list of dicts), unmodified, so the
    bronze layer can store the original API response. No parsing or object
    construction happens here.
    """
    api_key = get_csfloat_api_key()
    if not api_key:
        raise ValueError("CSFLOAT_API_KEY environment variable or secret is not set.")

    all_listings: List[dict] = []
    cursor = None

    headers = {
        "Authorization": api_key,
        "User-Agent": "Skinsense-Price-Aggregator/1.0"
    }

    while True:
        params = {
            "market_hash_name": market_hash_name,
            "limit": 50
        }
        if cursor:
            params["cursor"] = cursor

        data = _get_with_rate_limit(CSFLOAT_LISTINGS_URL, params, headers)

        all_listings.extend(data.get("data", []))

        cursor = data.get("cursor")
        if not cursor:
            break

    return all_listings


def test_connection():
    """
    Tests the connection to the CSFloat API by hitting the price-list endpoint.
    """
    api_key = get_csfloat_api_key()
    if not api_key:
        return {"status": "error", "message": "API Key not set"}

    headers = {
        "Authorization": api_key,
        "User-Agent": "Skinsense-Price-Aggregator/1.0"
    }

    try:
        response = requests.get(CSFLOAT_PRICE_LIST_URL, headers=headers, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return {"status": "success", "status_code": response.status_code}
    except requests.exceptions.RequestException as e:
        return {"status": "error", "message": str(e)}


if __name__ == "__main__":
    import os
    import sys
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(__file__), '..', '..', '..', '.env'))

    usage = (
        "Usage: python -m chalicelib.connectors.csfloat.client <endpoint> [key=value ...]\n"
        "  e.g. python -m chalicelib.connectors.csfloat.client listings 'market_hash_name=AK-47 | Redline (Field-Tested)' limit=5"
    )
    if len(sys.argv) < 2:
        print(usage, file=sys.stderr)
        sys.exit(2)

    endpoint = sys.argv[1]
    params = {}
    for arg in sys.argv[2:]:
        key, sep, value = arg.partition("=")
        if not sep:
            print(f"Invalid param {arg!r}, expected key=value", file=sys.stderr)
            sys.exit(2)
        params[key] = value

    try:
        fetch_endpoint(endpoint, params=params or None)
    except requests.exceptions.HTTPError as e:
        print(f"HTTP {e.response.status_code}: {e.response.text}", file=sys.stderr)
        sys.exit(1)
