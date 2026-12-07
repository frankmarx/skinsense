from chalice import Response
from chalicelib.orchestration.event_registry import enqueue_event
from chalicelib.orchestration.pipeline_registry import PIPELINES
from chalicelib.orchestration.sqs_registry import EVENT_REGISTRY
from chalicelib.models import JobLogDetails
from chalicelib.db import SessionLocal

# Params accepted by any event handler (union of handler signatures).
_KNOWN_PARAM_KEYS = {'market_hash_names'}

# Event params that must be present (and well-formed) when the event is
# triggered. Derived from the pipelines' required_params so the pipeline
# registry stays the single source of truth; events not listed here accept
# params optionally.
REQUIRED_EVENT_PARAMS = {
    event_type: list(definition.required_params)
    for event_type, definition in PIPELINES.items()
    if definition.required_params
}


def _validate_params(event_type: str, params) -> str | None:
    """
    Validates request params for an event. Returns an error message when
    invalid, or None when valid.

    ``market_hash_names`` accepts a non-empty list of strings or a single
    string (wrapped into a one-element list) so callers can pull a single
    skin by market hash name.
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

    names = params.get('market_hash_names')
    if 'market_hash_names' in params:
        if isinstance(names, str):
            if not names.strip():
                return "market_hash_names must be a non-empty string or list of strings"
            params['market_hash_names'] = [names]
        elif isinstance(names, list) and names and all(isinstance(n, str) and n.strip() for n in names):
            pass
        else:
            return "market_hash_names must be a non-empty string or list of non-empty strings"

    for key in REQUIRED_EVENT_PARAMS.get(event_type, []):
        if key not in params:
            return f"params.{key} is required for event type {event_type}"

    return None


def trigger_sync_handler(app):
    data = app.current_request.json_body or {}
    event_type = data.get('event_type')
    params = data.get('params')

    if not event_type or event_type not in EVENT_REGISTRY:
        return Response(
            body={"status": "error", "message": f"Unknown event type: {event_type}", "valid_event_types": list(EVENT_REGISTRY.keys())},
            status_code=400,
            headers={"Content-Type": "application/json"}
        )

    error = _validate_params(event_type, params)
    if error:
        return Response(
            body={"status": "error", "message": error},
            status_code=400,
            headers={"Content-Type": "application/json"}
        )

    event_id = enqueue_event(event_type, source='custom', params=params)
    return Response(
        body={
            "status": f"Event {event_type} queued",
            "event_id": event_id,
            "source": "custom",
            "params": params,
        },
        status_code=202,
        headers={"Content-Type": "application/json"}
    )


def get_logs_handler():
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
