"""
Measures CSFloat's /listings rate limit from its response headers, and
checks the per-skin query (def_index + paint_index), with about 8 API calls
in roughly 40 minutes. Nothing is written to S3 or a database.

Run from backend/ (AWS credentials needed to read the API key from the dev
secret, like run_job.py):

    venv/bin/python dev-scripts/probe_csfloat.py

Avoid the daily load (13:00 UTC): it uses the same key and would skew the
counts. Steps:

1. One /listings call: logs every rate-limit header.
2. Four more /listings calls a minute apart, two of them by def_index +
   paint_index: does Remaining drop by one per call (one page = one
   request), does Reset stay fixed (fixed window) or move (sliding), and
   does a per-skin query return every wear, StatTrak and Souvenir?
3. One /listings/price-list call: does it have its own budget?
4. Waits until the Reset time, then one more call: is Remaining back to
   Limit, and how long was the window?

The script never retries: a 429 is logged as a result.
"""

# ---- Settings: edit these -------------------------------------------------

SECONDS_BETWEEN_CALLS = 60
MAX_WAIT_FOR_RESET_SECONDS = 45 * 60   # Give up waiting for the reset after this
RESET_MARGIN_SECONDS = 5               # Call this long after the Reset time
# Per-skin queries: Karambit | Doppler Phase 1 (7 phases share the parent)
# and AK-47 | Redline (one paint, StatTrak exists).
PARENT_QUERIES = [
    {'def_index': 507, 'paint_index': 418},
    {'def_index': 7, 'paint_index': 282},
]
NAME_QUERY = {'market_hash_name': 'AK-47 | Redline (Field-Tested)'}

# ---------------------------------------------------------------------------

import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(BASE_DIR)

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', stream=sys.stdout)
log = logging.getLogger('probe')
for noisy in ('botocore', 'boto3', 'urllib3'):
    logging.getLogger(noisy).setLevel(logging.WARNING)

LISTINGS_URL = 'https://csfloat.com/api/v1/listings'
PRICE_LIST_URL = 'https://csfloat.com/api/v1/listings/price-list'


def api_key() -> str:
    """The CSFloat key from the dev stage's secret (or CSFLOAT_API_KEY)."""
    with open(os.path.join(BASE_DIR, '.chalice', 'config.json')) as f:
        stage_env = json.load(f)['stages']['dev']['environment_variables']
    os.environ['SECRETS_SECRET_NAME'] = stage_env['SECRETS_SECRET_NAME']
    os.environ.setdefault('AWS_REGION', 'us-east-1')
    from chalicelib.utils.config import get_csfloat_api_key
    key = get_csfloat_api_key()
    if not key:
        raise SystemExit("No CSFLOAT_API_KEY in the environment or the dev secret")
    return key


def reset_epoch(headers) -> float | None:
    """X-RateLimit-Reset as unix seconds (it may be sent in milliseconds)."""
    try:
        value = float(headers.get('X-RateLimit-Reset', ''))
    except ValueError:
        return None
    return value / 1000.0 if value > 1e12 else value


def call(label: str, url: str, key: str, params: dict | None = None) -> dict:
    """One GET, no retries. Logs status, rate-limit headers and a summary."""
    sent = time.time()
    response = requests.get(url, params=params, timeout=(10, 120),
                            headers={'Authorization': key, 'User-Agent': 'Skinsense-Price-Aggregator/1.0'})
    rate = {k: v for k, v in response.headers.items() if 'ratelimit' in k.lower() or k.lower() == 'retry-after'}
    reset = reset_epoch(response.headers)
    log.info(f"[{label}] HTTP {response.status_code} in {time.time() - sent:.1f}s; headers {rate}")
    if reset:
        log.info(f"[{label}] Reset at {datetime.fromtimestamp(reset, timezone.utc):%H:%M:%S} UTC "
                 f"({reset - time.time():.0f}s from now)")
    result = {'label': label, 'time': sent, 'status': response.status_code,
              'limit': response.headers.get('X-RateLimit-Limit'),
              'remaining': response.headers.get('X-RateLimit-Remaining'), 'reset': reset}
    if response.ok and url == LISTINGS_URL:
        body = response.json()
        rows = body.get('data', []) if isinstance(body, dict) else body
        items = [row.get('item', {}) for row in rows]
        result['cursor'] = body.get('cursor') if isinstance(body, dict) else None
        log.info(f"[{label}] {len(rows)} listings, next cursor: {'yes' if result['cursor'] else 'no'}")
        if items:
            names = Counter(item.get('market_hash_name') for item in items)
            log.info(f"[{label}] distinct names: {len(names)}; top: {names.most_common(6)}")
            log.info(f"[{label}] def/paint seen: "
                     f"{sorted({(i.get('def_index'), i.get('paint_index')) for i in items}, key=str)}; "
                     f"phases: {sorted({str(i.get('phase')) for i in items})}; "
                     f"stattrak: {sum(bool(i.get('is_stattrak')) for i in items)}, "
                     f"souvenir: {sum(bool(i.get('is_souvenir')) for i in items)}")
            created = [row.get('created_at') for row in rows]
            log.info(f"[{label}] created_at first/last: {created[0]} / {created[-1]}")
    elif response.ok:
        body = response.json()
        log.info(f"[{label}] {len(body) if isinstance(body, list) else 'non-list'} records")
    else:
        log.info(f"[{label}] body: {response.text[:300]}")
    return result


def main():
    key = api_key()
    results = []

    def step(label, url, params=None, wait=True):
        if wait and results:
            time.sleep(SECONDS_BETWEEN_CALLS)
        results.append(call(label, url, key, params))
        return results[-1]

    log.info("Step 1: one /listings call.")
    step('name query', LISTINGS_URL, {**NAME_QUERY, 'limit': 50}, wait=False)

    log.info(f"Step 2: four /listings calls, {SECONDS_BETWEEN_CALLS}s apart.")
    first_parent = step('parent query 1', LISTINGS_URL,
                        {**PARENT_QUERIES[0], 'sort_by': 'most_recent', 'limit': 50})
    page2 = {'cursor': first_parent['cursor']} if first_parent.get('cursor') else {}
    step('parent query 1, page 2', LISTINGS_URL,
         {**PARENT_QUERIES[0], 'sort_by': 'most_recent', 'limit': 50, **page2})
    step('parent query 2', LISTINGS_URL, {**PARENT_QUERIES[1], 'sort_by': 'most_recent', 'limit': 50})
    step('name query again', LISTINGS_URL, {**NAME_QUERY, 'limit': 50})

    log.info("Step 3: one /listings/price-list call.")
    step('price list', PRICE_LIST_URL)
    after_price = step('listings after price list', LISTINGS_URL, {**NAME_QUERY, 'limit': 50})

    log.info("Step 4: wait for the window to reset, then one more call.")
    reset = after_price.get('reset')
    if reset:
        wait = reset + RESET_MARGIN_SECONDS - time.time()
        if wait > MAX_WAIT_FOR_RESET_SECONDS:
            log.info(f"Reset is {wait:.0f}s away, over the {MAX_WAIT_FOR_RESET_SECONDS}s cap; waiting the cap.")
            wait = MAX_WAIT_FOR_RESET_SECONDS
        log.info(f"Sleeping {max(wait, 0):.0f}s.")
        time.sleep(max(wait, 0))
    else:
        log.info(f"No Reset header; waiting {MAX_WAIT_FOR_RESET_SECONDS}s.")
        time.sleep(MAX_WAIT_FOR_RESET_SECONDS)
    step('after reset', LISTINGS_URL, {**NAME_QUERY, 'limit': 50}, wait=False)

    log.info("Summary (paste this back):")
    start = results[0]['time']
    for r in results:
        reset_in = f"{r['reset'] - r['time']:.0f}s" if r['reset'] else '-'
        log.info(f"  +{r['time'] - start:6.0f}s  {r['label']:<28} HTTP {r['status']}  "
                 f"limit={r['limit']} remaining={r['remaining']} reset_in={reset_in}")


if __name__ == '__main__':
    main()
