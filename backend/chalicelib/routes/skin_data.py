from chalice import Response
from chalicelib.db import SessionLocal
from chalicelib.routes.access import require_signed_in
from chalicelib.models.silver.item_master import ItemMaster

# Pagination limits for GET /skin-data/items.
DEFAULT_LIMIT = 100
MAX_LIMIT = 500
DEFAULT_OFFSET = 0

# POST /skin-data/items/lookup: most names per request (a Steam inventory
# holds a few hundred to a few thousand items; the frontend batches), and
# the largest body accepted (1000 names of ~100 bytes each, with headroom).
MAX_LOOKUP_NAMES = 1000
MAX_LOOKUP_BODY_BYTES = 256 * 1024

# Signed-in responses may be cached for a minute by the user's own browser,
# never by a shared cache (CDN or proxy).
PRIVATE_CACHE_CONTROL = 'private, max-age=60'


def _parse_int(query_params, key, default):
    """
    Parses an integer query param. Returns (value, error message); exactly
    one is None.
    """
    raw = query_params.get(key)
    if raw is None:
        return default, None
    try:
        return int(raw), None
    except (TypeError, ValueError):
        return None, f"{key} must be an integer (got {raw!r})"


def _error(message, status_code=400):
    """A JSON error response."""
    return Response(
        body={"status": "error", "message": message},
        status_code=status_code,
        headers={"Content-Type": "application/json"},
    )


def _serialize_item(item):
    """One item_master row as the API returns it."""
    return {
        "item_id": str(item.item_id),
        "full_name": item.full_name,
        "item_type": item.item_type,
        "base_item": item.base_item,
        "finish": item.finish,
        "wear": item.wear,
        "stat_track": item.stat_track,
    }


@require_signed_in
def get_item_master_handler(app):
    """
    Endpoint to retrieve a page of items from the master table.

    Query params: ``limit`` (default 100, capped at 500) and ``offset``
    (default 0). Returns ``items``, ``total``, ``limit``, and ``offset``.
    Signed-in users only; responses carry Cache-Control: private, max-age=60.
    """
    query_params = app.current_request.query_params or {}
    limit, error = _parse_int(query_params, 'limit', DEFAULT_LIMIT)
    if error:
        return Response(
            body={"status": "error", "message": error},
            status_code=400,
            headers={"Content-Type": "application/json"},
        )
    offset, error = _parse_int(query_params, 'offset', DEFAULT_OFFSET)
    if error:
        return Response(
            body={"status": "error", "message": error},
            status_code=400,
            headers={"Content-Type": "application/json"},
        )
    if limit < 1:
        return Response(
            body={"status": "error", "message": "limit must be at least 1"},
            status_code=400,
            headers={"Content-Type": "application/json"},
        )
    if offset < 0:
        return Response(
            body={"status": "error", "message": "offset must be at least 0"},
            status_code=400,
            headers={"Content-Type": "application/json"},
        )
    limit = min(limit, MAX_LIMIT)

    with SessionLocal() as db:
        total = db.query(ItemMaster).count()
        items = (
            db.query(ItemMaster)
            .order_by(ItemMaster.full_name)
            .offset(offset)
            .limit(limit)
            .all()
        )

        item_data = [_serialize_item(item) for item in items]

        return Response(
            body={
                "items": item_data,
                "total": total,
                "limit": limit,
                "offset": offset,
            },
            status_code=200,
            headers={
                "Content-Type": "application/json",
                "Cache-Control": PRIVATE_CACHE_CONTROL,
            }
        )


@require_signed_in
def lookup_items_handler(app):
    """
    Endpoint to fetch the item master rows for a list of names.

    Body: ``{"names": ["AK-47 | Redline (Field-Tested)", ...]}``, at most
    MAX_LOOKUP_NAMES non-empty strings, matched exactly against
    ``item_master.full_name`` (as the ETLs match). Returns ``{"items": [...]}``
    in the same shape as GET /skin-data/items; names with no row are left
    out, and a name with duplicate rows returns each of them. Lets the home
    page load data for the user's inventory without paging the whole table.
    Signed-in users only.
    """
    raw_body = app.current_request.raw_body or b''
    if len(raw_body) > MAX_LOOKUP_BODY_BYTES:
        return _error(f"Request body exceeds the {MAX_LOOKUP_BODY_BYTES} byte limit")
    try:
        data = app.current_request.json_body
    except Exception:
        return _error("Body must be valid JSON")
    if not isinstance(data, dict):
        return _error("Body must be a JSON object")
    names = data.get('names')
    if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
        return _error("names must be a list of non-empty strings")
    names = list(dict.fromkeys(names))
    if len(names) > MAX_LOOKUP_NAMES:
        return _error(f"names may hold at most {MAX_LOOKUP_NAMES} entries")

    item_data = []
    if names:
        with SessionLocal() as db:
            items = (
                db.query(ItemMaster)
                .filter(ItemMaster.full_name.in_(names))
                .order_by(ItemMaster.full_name)
                .all()
            )
            item_data = [_serialize_item(item) for item in items]

    return Response(
        body={"items": item_data},
        status_code=200,
        headers={"Content-Type": "application/json"},
    )
