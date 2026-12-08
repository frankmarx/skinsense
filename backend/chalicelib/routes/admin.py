from chalice import Response
from chalicelib.orchestration.enqueue import enqueue_event
from chalicelib.orchestration.event_definitions import EVENT_DEFINITIONS
from chalicelib.routes.access import require_admin_group
from chalicelib.models import JobLogDetails
from chalicelib.db import SessionLocal

# Input limits for POST /events/sync (see docs/security.md).
MAX_BODY_BYTES = 10 * 1024
MAX_MARKET_HASH_NAMES = 25
MAX_NAME_LENGTH = 200

# Params accepted by any event handler: every event definition's required_params
# (from EVENT_DEFINITIONS, the single source of truth) plus the optional params in
# use. Optional today: 'market_hash_names' on etl_market_csgo_item_listing_details
# (narrows silver to those names; silver only ever loads items with
# item_master.track_listings = true, and omitting it loads every tracked item).
OPTIONAL_PARAMS = {'market_hash_names'}
_KNOWN_PARAM_KEYS = (
    {name for definition in EVENT_DEFINITIONS.values() for name in definition.required_params}
    | OPTIONAL_PARAMS
)

# Event params that must be present (and well-formed) when the event is
# triggered. Derived from the definitions' required_params so the event
# definitions stay the single source of truth; events not listed here accept
# params optionally.
REQUIRED_EVENT_PARAMS = {
    event_type: list(definition.required_params)
    for event_type, definition in EVENT_DEFINITIONS.items()
    if definition.required_params
}


def _validate_market_hash_names(names) -> tuple[list[str] | None, str | None]:
    """
    Validates the market_hash_names param.

    Must be a list of strings with 1–25 items (after deduplication) of
    1–200 chars each. Returns (deduplicated names, error message); exactly
    one is None.
    """
    if not isinstance(names, list):
        return None, "market_hash_names must be a list of strings"
    if not names:
        return None, "market_hash_names must contain at least one item"
    for name in names:
        if not isinstance(name, str) or not name.strip():
            return None, "market_hash_names must be a list of non-empty strings"
        if len(name) > MAX_NAME_LENGTH:
            return None, (
                f"market_hash_names items must be at most "
                f"{MAX_NAME_LENGTH} characters"
            )
    # Deduplicate, preserving order.
    deduplicated = list(dict.fromkeys(names))
    if not deduplicated:
        return None, "market_hash_names must contain at least one item"
    if len(deduplicated) > MAX_MARKET_HASH_NAMES:
        return None, (
            f"market_hash_names must have at most {MAX_MARKET_HASH_NAMES} "
            f"items (after deduplication), got {len(deduplicated)}"
        )
    return deduplicated, None


def _validate_params(event_type: str, params) -> str | None:
    """
    Validates request params for an event. Returns an error message when
    invalid, or None when valid. Mutates ``params`` in place with the
    deduplicated market_hash_names.
    """
    if params is None:
        missing = REQUIRED_EVENT_PARAMS.get(event_type, [])
        if missing:
            return f"params with {', '.join(missing)} is required for event type {event_type}"
        return None

    if not isinstance(params, dict) or not params:
        return "params must be a non-empty JSON object"

    unknown = [key for key in params if key not in _KNOWN_PARAM_KEYS]
    if unknown:
        return f"Unknown params: {', '.join(sorted(unknown))}"

    if 'market_hash_names' in params:
        deduplicated, error = _validate_market_hash_names(
            params['market_hash_names']
        )
        if error:
            return error
        params['market_hash_names'] = deduplicated

    for key in REQUIRED_EVENT_PARAMS.get(event_type, []):
        if key not in params:
            return f"params.{key} is required for event type {event_type}"

    return None


def _error_response(message: str, status_code: int = 400) -> Response:
    return Response(
        body={"status": "error", "message": message},
        status_code=status_code,
        headers={"Content-Type": "application/json"},
    )


@require_admin_group
def trigger_sync_handler(app):
    """
    Enqueues a pipeline event. Admin only (Cognito token + 'admin' group).

    Body limits (see docs/security.md): max 10 KB; params limited to known
    keys; market_hash_names is a deduplicated list of 1–25 strings of
    1–200 chars each.
    """
    raw_body = app.current_request.raw_body or b''
    if len(raw_body) > MAX_BODY_BYTES:
        return _error_response(
            f"Request body exceeds the {MAX_BODY_BYTES} byte limit"
        )

    data = app.current_request.json_body or {}
    event_type = data.get('event_type')
    params = data.get('params')

    if not isinstance(event_type, str) or not event_type:
        return _error_response("event_type must be a non-empty string")
    if event_type not in EVENT_DEFINITIONS:
        return _error_response(
            f"Unknown event type: {event_type}", status_code=400
        )

    error = _validate_params(event_type, params)
    if error:
        return _error_response(error)

    event_id = enqueue_event(event_type, source='custom', params=params)
    return Response(
        body={
            "status": f"Event {event_type} queued",
            "event_id": event_id,
            "source": "custom",
            "params": params,
        },
        status_code=202,
        headers={"Content-Type": "application/json"},
    )


@require_admin_group
def get_logs_handler(app):
    with SessionLocal() as db:
        logs = db.query(JobLogDetails).order_by(JobLogDetails.start_time.desc()).limit(100).all()

        log_data = []
        for log in logs:
            log_data.append({
                "id": log.id,
                "job_id": str(log.job_id),
                "event_id": str(log.event_id),
                "action": log.action,
                "stage": log.stage,
                "datasource_id": log.datasource_id,
                "record_count": log.record_count,
                "status": log.status,
                "error_message": log.error_message,
                "start_time": log.start_time.isoformat() if log.start_time else None,
                "end_time": log.end_time.isoformat() if log.end_time else None
            })

        return Response(
            body={"logs": log_data},
            status_code=200,
            headers={"Content-Type": "application/json"}
        )
