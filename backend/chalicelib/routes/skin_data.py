from chalice import Response
from chalicelib.db import SessionLocal
from chalicelib.routes.access import require_signed_in
from chalicelib.models.silver.item_master import ItemMaster

# Pagination limits for GET /skin-data/items.
DEFAULT_LIMIT = 100
MAX_LIMIT = 500
DEFAULT_OFFSET = 0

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

        item_data = []
        for item in items:
            item_data.append({
                "item_id": str(item.item_id),
                "full_name": item.full_name,
                "item_type": item.item_type,
                "base_item": item.base_item,
                "finish": item.finish,
                "wear": item.wear,
                "stat_track": item.stat_track
            })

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
