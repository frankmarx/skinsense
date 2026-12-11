"""
market.csgo.com API client.

Docs are a JS app (https://market.csgo.com/en/api/content/start); endpoint
behavior was verified by probing.

Conventions:
- Auth: API key passed as a ``key`` query parameter (never a header) on keyed
  routes. The full-export endpoints used here are public/keyless; the key
  getter exists for the keyed routes we may add later (e.g.
  /v2/search-item-by-hash-name).
- Money: integer USD mills (thousandths) — 26935 = $26.935.
- Rate limit: a HARD limit — more than 5 requests/second and the API key is
  deleted. The client throttles every request to stay safely below it.
- The full export is regenerated continuously: the index lists the current
  chunk filenames and the column order (``format``); chunk rows are
  positional arrays in that order.
"""
import time

import requests
from chalicelib.connectors import REQUEST_TIMEOUT

from chalicelib.utils.config import get_market_csgo_api_key

MARKET_CSGO_BASE_URL = "https://market.csgo.com/api"
FULL_EXPORT_INDEX_URL = f"{MARKET_CSGO_BASE_URL}/full-export/USD.json"
FULL_EXPORT_CHUNK_URL = f"{MARKET_CSGO_BASE_URL}/full-export/{{chunk_name}}"
PRICES_URL = f"{MARKET_CSGO_BASE_URL}/v2/prices/USD.json"

# market.csgo.com deletes the API key above 5 requests/second. Throttle to at
# most 4 requests/second to leave headroom for jitter and other traffic.
MIN_REQUEST_INTERVAL_SECONDS = 0.25

_headers = {
    "User-Agent": "Skinsense-Price-Aggregator/1.0"
}

_last_request_ts = 0.0


def _throttle():
    """
    Sleeps just enough to keep the global request rate under
    MIN_REQUEST_INTERVAL_SECONDS. Shared across all client functions so a
    mix of index/chunk calls still respects the provider's hard limit.
    """
    global _last_request_ts
    now = time.monotonic()
    wait = _last_request_ts + MIN_REQUEST_INTERVAL_SECONDS - now
    if wait > 0:
        time.sleep(wait)
    _last_request_ts = time.monotonic()


def _get_json(url: str, params: dict = None) -> dict | list:
    """
    GETs a market.csgo.com URL and returns the parsed JSON, throttled.

    Raises on failure (no swallowing) so job logging records truthful
    'Failed' statuses.
    """
    _throttle()
    response = requests.get(url, params=params, headers=_headers, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()


def get_full_export_index() -> dict:
    """
    Retrieves the full-export index: the current chunk list plus the column
    order. Returns the raw parsed API response (dict), unmodified, so the
    bronze layer can store it verbatim.

    Shape (verified live):
        {"success": true, "time": 1792807546, "currency": "USD",
         "format": ["price", "id", ...], "items": ["<chunk>.json", ...]}
    """
    return _get_json(FULL_EXPORT_INDEX_URL)


def get_full_export_chunk(chunk_name: str) -> list:
    """
    Retrieves one full-export chunk by filename (from the index ``items``
    list). Each chunk holds up to 10,000 listings covering every item; rows
    are positional arrays in the index ``format`` order. Returns the raw
    parsed rows (list of lists), unmodified.
    """
    return _get_json(FULL_EXPORT_CHUNK_URL.format(chunk_name=chunk_name))


def get_prices() -> dict:
    """
    Retrieves the per-item price summary: for every item with at least one
    offer, the lowest offer price and the number of offers. Public
    (keyless), one request. Returns the raw parsed API response (dict),
    unmodified, so the bronze layer can store it verbatim.

    Shape (verified live 2026-12-08, ~27.8k items):
        {"success": true, "time": 1796756432, "currency": "USD",
         "items": [{"market_hash_name": "...", "volume": 12,
                    "price": "69.014"}, ...]}

    Unlike the rest of the API, ``price`` here is a decimal string in
    dollars, not integer mills. ``volume`` is the offer count; it matched
    the full export's per-item listing count (median difference 0).
    """
    return _get_json(PRICES_URL)


def test_connection():
    """
    Tests the connection to market.csgo.com by hitting the keyless
    full-export index endpoint.
    """
    try:
        response = requests.get(FULL_EXPORT_INDEX_URL, headers=_headers, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        return {"status": "success", "status_code": response.status_code}
    except requests.exceptions.RequestException as e:
        return {"status": "error", "message": str(e)}


def get_api_key_status():
    """
    Reports whether a market.csgo.com API key is configured (for the keyed
    routes; the full-export endpoints used by the loader are keyless).
    """
    return {"key_configured": bool(get_market_csgo_api_key())}
