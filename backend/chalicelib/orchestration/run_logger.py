"""
Lifecycle logging for the four run levels (see docs/flows/pipeline-run.md):

- ``event_log_details``: one row per event (schedule trigger or manual run).
- ``manager_log_details``: one row per manager run (one SQS message).
- ``job_log_details``: one row per job (one ETL run inside a manager).
- ``operation_log_details``: one row per operation (one stage of a job).

Every function opens its own short session and commits, so each row
change is visible immediately and survives a failure later in the run.

Statuses: events have none (they only record what fired; see
``event_status``). Managers go ``Queued`` -> ``Running`` ->
``Completed``/``Failed``. Jobs and operations go ``Running`` ->
``Completed``/``Failed``; a job that never ran because an earlier job in
its manager failed is ``Skipped``.
"""
import datetime
import uuid
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError

from chalicelib.db import SessionLocal
from chalicelib.utils import log_context
from chalicelib.models import (
    EventLogDetails,
    JobLogDetails,
    ManagerLogDetails,
    OperationLogDetails,
)

# Error messages are truncated before persisting so a huge traceback can
# never blow up the log row.
ERROR_MESSAGE_MAX_LENGTH = 2000

INTERRUPTED_MESSAGE = (
    'interrupted: the Lambda ended before the manager finished '
    '(timeout or crash); not re-run automatically'
)


def format_error_message(error: BaseException | str | None) -> str | None:
    """
    Formats an exception (type + message) or raw string for storage,
    truncated to ERROR_MESSAGE_MAX_LENGTH. Returns None for no error.
    """
    if error is None:
        return None
    if isinstance(error, BaseException):
        text = f"{type(error).__name__}: {error}"
    else:
        text = str(error)
    return text[:ERROR_MESSAGE_MAX_LENGTH]


def _now() -> datetime.datetime:
    """
    The current time in UTC, naive to match the run-log columns. Explicitly
    UTC so runs from a developer's machine are stored like Lambda's.
    """
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------

def create_event(source: str, event_name: str, event_id: str | None = None) -> str | None:
    """
    Inserts an event row. Events have no status: an event's outcome is its
    managers' (``event_status`` derives one for display).

    Args:
        source: 'scheduled', 'manual', or 'local' (dev-scripts/run_job.py).
        event_name: What fired: the SCHEDULES key for a schedule; for a
            manual run, the schedule, manager or ``manual_<job>`` run.
        event_id: The EventBridge event ID for scheduled events; generated
            when None.

    Returns:
        str | None: The event ID, or None when an event with this ID
        already exists (a duplicate EventBridge delivery).
    """
    event_id = str(event_id or uuid.uuid4())
    with SessionLocal() as db:
        db.add(EventLogDetails(
            event_id=event_id,
            event_name=event_name,
            source=source,
            event_time=_now(),
        ))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return None
    return event_id


def event_status(manager_statuses: list[str]) -> str:
    """
    An event's status, derived from its managers' statuses: 'Running' while
    any is Queued or Running, else 'Failed' if any failed, else 'Completed'.
    """
    if any(status in ('Queued', 'Running') for status in manager_statuses):
        return 'Running'
    if any(status == 'Failed' for status in manager_statuses):
        return 'Failed'
    return 'Completed'


# --------------------------------------------------------------------------
# Managers
# --------------------------------------------------------------------------

def create_manager(event_id: str, manager_name: str, position: int) -> str:
    """Inserts a manager row with status 'Queued'. Returns its manager ID."""
    manager_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(ManagerLogDetails(
            manager_id=manager_id,
            event_id=event_id,
            manager_name=manager_name,
            position=position,
            status='Queued',
            start_time=_now(),
        ))
        db.commit()
    return manager_id


def claim_manager(
    manager_id: str,
    log_group: str | None = None,
    log_stream: str | None = None,
    lambda_request_id: str | None = None,
) -> str:
    """
    Moves a Queued manager to Running, just before the consumer runs it,
    and records where the consumer Lambda invocation logs (CloudWatch log
    group, log stream and request ID; None outside Lambda).

    Returns:
        str: The outcome:

        - 'claimed': it was Queued and is now Running; run it.
        - 'finished': it already ended (an SQS redelivery); skip it.
        - 'interrupted': it was already Running, so an earlier delivery's
          Lambda ended mid-run (timeout or crash). It is marked Failed
          with its unfinished jobs and operations, and must not be re-run.
        - 'missing': no such manager row.
    """
    with SessionLocal() as db:
        manager = db.query(ManagerLogDetails).filter(
            ManagerLogDetails.manager_id == manager_id
        ).with_for_update().first()
        if manager is None:
            return 'missing'
        if manager.end_time is not None:
            return 'finished'
        if manager.status == 'Running':
            _interrupt_manager(db, manager)
            db.commit()
            return 'interrupted'
        manager.status = 'Running'
        manager.start_time = _now()
        manager.log_group = log_group
        manager.log_stream = log_stream
        manager.lambda_request_id = lambda_request_id
        db.commit()
        return 'claimed'


def _interrupt_manager(db, manager: ManagerLogDetails) -> None:
    """Marks a manager and its unfinished jobs and operations Failed."""
    now = _now()
    jobs = db.query(JobLogDetails).filter(JobLogDetails.manager_id == manager.manager_id).all()
    job_ids = [job.job_id for job in jobs]
    if job_ids:
        for operation in db.query(OperationLogDetails).filter(
            OperationLogDetails.job_id.in_(job_ids),
            OperationLogDetails.end_time.is_(None),
        ):
            operation.status = 'Failed'
            operation.end_time = now
            operation.error_message = INTERRUPTED_MESSAGE
    for job in jobs:
        if job.end_time is None:
            job.status = 'Failed'
            job.end_time = now
            job.error_message = INTERRUPTED_MESSAGE
    manager.status = 'Failed'
    manager.end_time = now
    manager.error_message = INTERRUPTED_MESSAGE


def finish_manager(manager_id: str, success: bool, error_message: BaseException | str | None = None) -> None:
    """Marks a manager Completed or Failed and stamps its end time."""
    with SessionLocal() as db:
        manager = db.query(ManagerLogDetails).filter(
            ManagerLogDetails.manager_id == manager_id
        ).first()
        if manager is None:
            raise RuntimeError(f"Cannot finish manager '{manager_id}': not found in manager_log_details.")
        if manager.end_time is not None:
            raise RuntimeError(f"Cannot finish manager '{manager_id}': already finished ({manager.status}).")
        manager.status = 'Completed' if success else 'Failed'
        manager.end_time = _now()
        manager.error_message = format_error_message(error_message)
        db.commit()


# --------------------------------------------------------------------------
# Jobs
# --------------------------------------------------------------------------

def create_job(manager_id: str, job_name: str, position: int,
               datasource_id: int | None = None, params: dict | None = None) -> str:
    """Inserts a job row with status 'Running'. Returns its job ID."""
    job_id = str(uuid.uuid4())
    with SessionLocal() as db:
        db.add(JobLogDetails(
            job_id=job_id,
            manager_id=manager_id,
            job_name=job_name,
            position=position,
            datasource_id=datasource_id,
            params=params or {},
            status='Running',
            start_time=_now(),
        ))
        db.commit()
    return job_id


def skip_job(manager_id: str, job_name: str, position: int, reason: str,
             datasource_id: int | None = None) -> str:
    """Inserts a finished job row with status 'Skipped' (it never ran)."""
    job_id = str(uuid.uuid4())
    now = _now()
    with SessionLocal() as db:
        db.add(JobLogDetails(
            job_id=job_id,
            manager_id=manager_id,
            job_name=job_name,
            position=position,
            datasource_id=datasource_id,
            params={},
            status='Skipped',
            error_message=format_error_message(reason),
            start_time=now,
            end_time=now,
        ))
        db.commit()
    return job_id


def finish_job(job_id: str, success: bool, error_message: BaseException | str | None = None) -> None:
    """Marks a job Completed or Failed and stamps its end time."""
    with SessionLocal() as db:
        job = db.query(JobLogDetails).filter(JobLogDetails.job_id == job_id).first()
        if job is None:
            raise RuntimeError(f"Cannot finish job '{job_id}': not found in job_log_details.")
        if job.end_time is not None:
            raise RuntimeError(f"Cannot finish job '{job_id}': already finished ({job.status}).")
        job.status = 'Completed' if success else 'Failed'
        job.end_time = _now()
        job.error_message = format_error_message(error_message)
        db.commit()


# --------------------------------------------------------------------------
# Operations
# --------------------------------------------------------------------------

class OperationHandle:
    """
    Mutable handle for one running operation, yielded by ``operation()``.

    The runner sets ``record_count`` (and optionally ``error_message``, a
    note such as ``bad_rows=0``) inside the ``with`` block; both are
    persisted when the operation finishes successfully. ``op_id`` keys the
    bronze objects and silver lineage.
    """

    def __init__(self, op_id: str):
        self.op_id = op_id
        self.record_count: int | None = None
        self.error_message: str | None = None


def create_operation(job_id: str, stage: str, action: str) -> str:
    """
    Inserts an operation row with status 'Running'. Returns its op ID.

    Raises:
        RuntimeError: If the job has another operation still in progress
            (operations of a job never run in parallel).
    """
    with SessionLocal() as db:
        in_progress = db.query(OperationLogDetails).filter(
            OperationLogDetails.job_id == job_id,
            OperationLogDetails.end_time.is_(None),
        ).first()
        if in_progress:
            raise RuntimeError(
                f"Cannot start {stage} for job '{job_id}': operation "
                f"'{in_progress.op_id}' ({in_progress.stage}) is still in progress."
            )
        op_id = str(uuid.uuid4())
        db.add(OperationLogDetails(
            op_id=op_id,
            job_id=job_id,
            stage=stage,
            action=action,
            status='Running',
            start_time=_now(),
        ))
        db.commit()
    return op_id


def finish_operation(op_id: str, success: bool, record_count: int | None = None,
                     error_message: BaseException | str | None = None) -> None:
    """Marks an operation Completed or Failed, with its record count and note."""
    with SessionLocal() as db:
        operation = db.query(OperationLogDetails).filter(OperationLogDetails.op_id == op_id).first()
        if operation is None:
            raise RuntimeError(f"Cannot finish operation '{op_id}': not found in operation_log_details.")
        if operation.end_time is not None:
            raise RuntimeError(f"Cannot finish operation '{op_id}': already finished ({operation.status}).")
        operation.status = 'Completed' if success else 'Failed'
        operation.end_time = _now()
        if record_count is not None:
            operation.record_count = record_count
        operation.error_message = format_error_message(error_message)
        db.commit()


@contextmanager
def operation(job_id: str, stage: str, action: str | None = None):
    """
    Runs a block of work as one operation of a job.

    Creates the operation (status 'Running') on entry, marks it 'Completed'
    when the block exits cleanly, or 'Failed' (with the exception) and
    re-raises when the block raises, so later stages never start.

    Yields:
        OperationHandle: exposes ``op_id`` and settable ``record_count``
        and ``error_message``.
    """
    op_id = create_operation(job_id, stage, action or stage)
    handle = OperationHandle(op_id)
    try:
        # Lines logged inside the block are stamped op=<op_id>.
        with log_context.bind(op_id=op_id):
            yield handle
    except Exception as e:
        finish_operation(op_id, success=False, error_message=e)
        raise
    finish_operation(op_id, success=True, record_count=handle.record_count, error_message=handle.error_message)
