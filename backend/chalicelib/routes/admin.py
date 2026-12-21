import datetime
import logging
import uuid

from botocore.exceptions import BotoCoreError, ClientError
from chalice import Response

from chalicelib.db import SessionLocal
from chalicelib.models import (
    EventLogDetails,
    JobLogDetails,
    ManagerLogDetails,
    OperationLogDetails,
)
from chalicelib.orchestration import run_logger
from chalicelib.orchestration.definitions import JOB_DEFINITIONS, MANAGERS, SCHEDULES
from chalicelib.orchestration.enqueue import dispatch_job, dispatch_manager, dispatch_schedule
from chalicelib.routes.access import require_admin_group
from chalicelib.utils.cloudwatch import cloudwatch_log_url, fetch_log_lines

logger = logging.getLogger('chalice')

# Input limits for POST /events/sync.
MAX_BODY_BYTES = 10 * 1024
MAX_MARKET_HASH_NAMES = 25
MAX_NAME_LENGTH = 200

# Events returned by GET /logs (newest first), each with its managers,
# jobs and operations.
LOG_EVENT_LIMIT = 50

# Params accepted by a single-job run: every job's required_params (from
# JOB_DEFINITIONS, the single source of truth) plus the optional params in
# use. Optional today: 'market_hash_names' on csfloat_item_listing_details
# (which items to pull; every tracked item when omitted) and on
# market_csgo_item_listing_details (narrows silver to those names; silver
# only ever loads items with item_master.track_listings = true).
OPTIONAL_PARAMS = {'market_hash_names'}
_KNOWN_PARAM_KEYS = (
    {name for definition in JOB_DEFINITIONS.values() for name in definition.required_params}
    | OPTIONAL_PARAMS
)

# Job params that must be present (and well-formed) when a job is run.
REQUIRED_JOB_PARAMS = {
    job_name: list(definition.required_params)
    for job_name, definition in JOB_DEFINITIONS.items()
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


def _validate_params(job_name: str, params) -> str | None:
    """
    Validates request params for a single job. Returns an error message
    when invalid, or None when valid. Mutates ``params`` in place with the
    deduplicated market_hash_names.
    """
    if params is None:
        missing = REQUIRED_JOB_PARAMS.get(job_name, [])
        if missing:
            return f"params with {', '.join(missing)} is required for job {job_name}"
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

    for key in REQUIRED_JOB_PARAMS.get(job_name, []):
        if key not in params:
            return f"params.{key} is required for job {job_name}"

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
    Dispatches a manual event. Admin only (Cognito token + 'admin' group).

    The body names exactly one of:

    - ``{"schedule": "once_daily"}``: every manager in a schedule, now;
    - ``{"manager": "load_skinport"}``: one manager;
    - ``{"job": "csfloat_item_listing_details", "params": {...}}``: one
      job, with optional params (only a job takes params).

    Body limits: max 10 KB; params limited to known
    keys; market_hash_names is a deduplicated list of 1–25 strings of
    1–200 chars each.
    """
    raw_body = app.current_request.raw_body or b''
    if len(raw_body) > MAX_BODY_BYTES:
        return _error_response(
            f"Request body exceeds the {MAX_BODY_BYTES} byte limit"
        )

    data = app.current_request.json_body or {}
    if not isinstance(data, dict):
        return _error_response("Body must be a JSON object")
    targets = [key for key in ('schedule', 'manager', 'job') if key in data]
    if len(targets) != 1:
        return _error_response("Body must name exactly one of schedule, manager or job")
    kind = targets[0]
    name = data[kind]
    params = data.get('params')

    if not isinstance(name, str) or not name:
        return _error_response(f"{kind} must be a non-empty string")
    known = {'schedule': SCHEDULES, 'manager': MANAGERS, 'job': JOB_DEFINITIONS}[kind]
    if name not in known:
        return _error_response(f"Unknown {kind}: {name}")
    if kind != 'job' and params is not None:
        return _error_response("params are only accepted with a job")

    if kind == 'job':
        error = _validate_params(name, params)
        if error:
            return _error_response(error)
        event_id = dispatch_job(name, params=params)
    elif kind == 'manager':
        event_id = dispatch_manager(name)
    else:
        event_id = dispatch_schedule(name, source='manual')

    return Response(
        body={
            "status": f"{kind.capitalize()} {name} queued",
            "event_id": event_id,
            "source": "manual",
            kind: name,
            "params": params,
        },
        status_code=202,
        headers={"Content-Type": "application/json"},
    )


def _utc_iso(value):
    """
    A run-log time as ISO 8601 with its UTC offset. The columns are naive
    UTC; without the offset, browsers would read them as local time.
    """
    return value.replace(tzinfo=datetime.timezone.utc).isoformat() if value else None


@require_admin_group
def get_logs_handler(app):
    """
    Returns the newest events (up to LOG_EVENT_LIMIT), each with its
    managers, each manager with its jobs, each job with its operations,
    in run order. Events store no status: each event's ``status`` is
    derived from its managers (``run_logger.event_status``), and its
    ``end_time`` is its last manager's once none is still running.
    """
    with SessionLocal() as db:
        events = db.query(EventLogDetails).order_by(
            EventLogDetails.event_time.desc(), EventLogDetails.id.desc()
        ).limit(LOG_EVENT_LIMIT).all()
        event_ids = [event.event_id for event in events]
        managers = db.query(ManagerLogDetails).filter(
            ManagerLogDetails.event_id.in_(event_ids)
        ).order_by(ManagerLogDetails.position).all() if event_ids else []
        manager_ids = [manager.manager_id for manager in managers]
        jobs = db.query(JobLogDetails).filter(
            JobLogDetails.manager_id.in_(manager_ids)
        ).order_by(JobLogDetails.position).all() if manager_ids else []
        job_ids = [job.job_id for job in jobs]
        operations = db.query(OperationLogDetails).filter(
            OperationLogDetails.job_id.in_(job_ids)
        ).order_by(OperationLogDetails.start_time, OperationLogDetails.id).all() if job_ids else []

        operations_by_job = {}
        for operation in operations:
            operations_by_job.setdefault(operation.job_id, []).append({
                "op_id": str(operation.op_id),
                "stage": operation.stage,
                "action": operation.action,
                "status": operation.status,
                "record_count": operation.record_count,
                "error_message": operation.error_message,
                "start_time": _utc_iso(operation.start_time),
                "end_time": _utc_iso(operation.end_time),
            })
        jobs_by_manager = {}
        for job in jobs:
            jobs_by_manager.setdefault(job.manager_id, []).append({
                "job_id": str(job.job_id),
                "job_name": job.job_name,
                "datasource_id": job.datasource_id,
                "params": job.params,
                "status": job.status,
                "error_message": job.error_message,
                "start_time": _utc_iso(job.start_time),
                "end_time": _utc_iso(job.end_time),
                "operations": operations_by_job.get(job.job_id, []),
            })
        managers_by_event = {}
        for manager in managers:
            managers_by_event.setdefault(manager.event_id, []).append({
                "manager_id": str(manager.manager_id),
                "manager_name": manager.manager_name,
                "status": manager.status,
                "error_message": manager.error_message,
                "start_time": _utc_iso(manager.start_time),
                "end_time": _utc_iso(manager.end_time),
                "lambda_request_id": manager.lambda_request_id,
                "cloudwatch_url": cloudwatch_log_url(
                    manager.log_group, manager.log_stream, manager.start_time, manager.end_time
                ),
                "jobs": jobs_by_manager.get(manager.manager_id, []),
            })
        log_data = []
        for event in events:
            event_managers = managers_by_event.get(event.event_id, [])
            status = run_logger.event_status([m["status"] for m in event_managers])
            end_times = [m["end_time"] for m in event_managers if m["end_time"]]
            log_data.append({
                "event_id": str(event.event_id),
                "event_name": event.event_name,
                "source": event.source,
                "event_time": _utc_iso(event.event_time),
                "status": status,
                "end_time": max(end_times) if status != 'Running' and end_times else None,
                "managers": event_managers,
            })

        return Response(
            body={"events": log_data},
            status_code=200,
            headers={"Content-Type": "application/json"},
        )


# Longest next_token accepted by GET /logs/managers/{manager_id}.
# CloudWatch forward tokens are about 60 characters.
MAX_LOG_TOKEN_LENGTH = 512


@require_admin_group
def get_manager_logs_handler(app, manager_id):
    """
    Returns a manager's CloudWatch log lines, for the health page's live
    log panel. Admin only.

    Query string: optional ``next_token`` from the previous response.
    Without it, lines start at the manager's start time; with it, only
    lines written since the previous call come back. The page polls with
    the returned token while ``status`` is 'Running'.

    Response: ``{"manager_id", "status", "lines": [{"timestamp": <epoch
    ms>, "message"}], "next_token", "cloudwatch_url"}``. A manager that
    hasn't been claimed by a consumer yet (no log stream) returns no lines
    and a null token. 404 for an unknown manager, 502 when CloudWatch
    can't be read.
    """
    try:
        manager_uuid = uuid.UUID(manager_id)
    except (TypeError, ValueError):
        return _error_response("manager_id must be a UUID")

    query = app.current_request.query_params or {}
    next_token = query.get('next_token') or None
    if next_token is not None and len(next_token) > MAX_LOG_TOKEN_LENGTH:
        return _error_response("next_token is too long")

    with SessionLocal() as db:
        manager = db.query(ManagerLogDetails).filter(
            ManagerLogDetails.manager_id == manager_uuid
        ).one_or_none()
        if manager is None:
            return _error_response(f"Unknown manager: {manager_id}", status_code=404)
        status = manager.status
        log_group, log_stream = manager.log_group, manager.log_stream
        start_time, end_time = manager.start_time, manager.end_time

    body = {
        "manager_id": str(manager_uuid),
        "status": status,
        "lines": [],
        "next_token": None,
        "cloudwatch_url": cloudwatch_log_url(log_group, log_stream, start_time, end_time),
    }
    if log_group and log_stream:
        try:
            body.update(fetch_log_lines(
                log_group, log_stream, start_time,
                # Open-ended while running, so new lines keep coming.
                end_time if status != 'Running' else None,
                next_token,
            ))
        except (BotoCoreError, ClientError) as error:
            logger.exception("Reading CloudWatch logs for manager %s failed", manager_id)
            return _error_response(f"Couldn't read CloudWatch logs: {error}", status_code=502)

    return Response(body=body, status_code=200, headers={"Content-Type": "application/json"})
