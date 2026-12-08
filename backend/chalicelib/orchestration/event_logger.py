import datetime
import uuid
from contextlib import contextmanager
from chalicelib.db import SessionLocal
from chalicelib.models.common.job_log_details import JobLogDetails
from chalicelib.models.common.event_log_details import EventLogDetails

# Error messages are truncated before persisting so a huge traceback can
# never blow up the log row.
ERROR_MESSAGE_MAX_LENGTH = 2000


def _format_error_message(error: BaseException | str | None) -> str | None:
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


class JobHandle:
    """
    Mutable handle for one running job, yielded by ``EventLogger.job()``.

    The runner sets ``record_count`` inside the ``with`` block; it is
    persisted when the job finishes successfully. ``error_message`` may
    also be set for a job that succeeds (e.g. a ``bad_rows=<n>`` note); a
    failure's exception replaces it. ``job_id`` is the job's
    job_log_details.job_id, used to key bronze objects and silver lineage.
    """

    def __init__(self, job_id: str):
        self.job_id = job_id
        self.record_count: int | None = None
        self.error_message: str | None = None


class EventLogger:
    """Unified logger for the event and job lifecycle.

    An EventLogger is created either for a NEW event (passing ``event_type``
    and ``source``) or for an EXISTING event (passing ``event_id``, which is
    looked up in the database). New events get a freshly generated UUID that
    is saved to the object until ``create_event()`` persists it.

    Event statuses (``event_log_details.status``): ``Queued`` when created,
    ``Running`` while the consumer executes it, then ``Completed`` or
    ``Failed`` (with ``error_message``) when ``finish_event()`` is called.
    Job statuses behave the same per job, plus a ``stage``
    (extract/bronze_load/silver_transform/check), ``record_count``, and
    ``error_message`` on failure. Historical rows predating these columns
    have NULL values.

    Lifecycle:
        EventLogger(event_type, source) -> create_event() [Queued]
            -> start_event() [Running] -> finish_event(success) [Completed/Failed]
        EventLogger(event_id) -> job(stage, action) -> JobHandle
    """

    def __init__(self, event_id=None, event_type=None, source=None):
        """Initialize the logger for a new or existing event.

        Args:
            event_id (str): ID of an existing event to attach to. When
                provided, ``event_type`` and ``source`` must be omitted; the
                rest of the event's information is loaded from the database.
            event_type (str): Type of a new event (e.g. 'etl_csfloat_test_connection').
                Required (with ``source``) when ``event_id`` is omitted.
            source (str): Origin of a new event ('scheduled' or 'custom').
                Required (with ``event_type``) when ``event_id`` is omitted.

        Returns:
            None. A UUID is generated for new events and stored on the object.

        Raises:
            ValueError: If the arguments do not match one of the two valid
                constructor modes, or if ``event_id`` does not exist in
                event_log_details.
        """
        if event_id is not None:
            if event_type is not None or source is not None:
                raise ValueError(
                    "Invalid EventLogger arguments: pass either event_id alone "
                    "to attach to an existing event, or event_type and source "
                    "to create a new one, not a combination of both."
                )
            with SessionLocal() as db:
                event = db.query(EventLogDetails).filter(
                    EventLogDetails.event_id == event_id
                ).first()
            if not event:
                raise ValueError(
                    f"Event '{event_id}' not found in event_log_details. "
                    "Only existing event IDs may be passed to EventLogger."
                )
            self.event_id = event.event_id
            self.event_type = event.event_type
            self.source = event.source
        else:
            if not event_type or not source:
                raise ValueError(
                    "Invalid EventLogger arguments: a new event requires both "
                    "event_type and source."
                )
            self.event_id = str(uuid.uuid4())
            self.event_type = event_type
            self.source = source

    def create_event(self):
        """Persist the event to event_log_details with status 'Queued'.

        Inserts a row for the event using the ID generated at construction,
        stamping the start time, status 'Queued', and the datasource_id
        from the event's EVENT_DEFINITIONS entry (None for cross-source pipelines
        and unknown event types). The event's end time remains unset until
        ``finish_event()`` is called.

        Returns:
            str: The event ID.

        Raises:
            RuntimeError: If an event with this ID already exists in
                event_log_details. IDs are UUIDs generated by this class, so
                a collision should never occur; seeing this error indicates
                a duplicate or buggy call.
        """
        # Imported here to keep the module import graph acyclic.
        from chalicelib.orchestration.event_definitions import EVENT_DEFINITIONS

        definition = EVENT_DEFINITIONS.get(self.event_type)
        datasource_id = definition.datasource_id if definition else None

        with SessionLocal() as db:
            existing = db.query(EventLogDetails).filter(
                EventLogDetails.event_id == self.event_id
            ).first()
            if existing:
                raise RuntimeError(
                    f"Cannot create event '{self.event_id}': an event with "
                    "this ID already exists in event_log_details."
                )
            log = EventLogDetails(
                event_id=self.event_id,
                event_type=self.event_type,
                source=self.source,
                status='Queued',
                datasource_id=datasource_id,
                start_time=datetime.datetime.now()
            )
            db.add(log)
            db.commit()
        return self.event_id

    def start_event(self):
        """Mark the event 'Running', just before the consumer executes it.

        Raises:
            RuntimeError: If the event does not exist in event_log_details,
                or if it is already finished (has an end time) — e.g. an
                SQS redelivery of an event that already ran to completion.
        """
        with SessionLocal() as db:
            event = db.query(EventLogDetails).filter(
                EventLogDetails.event_id == self.event_id
            ).first()
            if not event:
                raise RuntimeError(
                    f"Cannot start event '{self.event_id}': event not found "
                    "in event_log_details. Call create_event() first."
                )
            if event.end_time is not None:
                raise RuntimeError(
                    f"Cannot start event '{self.event_id}': the event is "
                    f"already finished (status '{event.status}', end time "
                    f"{event.end_time.isoformat()})."
                )
            event.status = 'Running'
            db.commit()

    def finish_event(self, success: bool, error_message: str | BaseException | None = None):
        """Close the event out with a final status and end time.

        Args:
            success (bool): True marks the event 'Completed'; False marks
                it 'Failed'.
            error_message (str | BaseException | None): Why the event
                failed; stored truncated to 2000 chars. Pass an exception or
                its message; None leaves the column NULL.

        Returns:
            None.

        Raises:
            RuntimeError: If the event does not exist in event_log_details,
                or if it already has an end time (i.e. ``finish_event()`` was
                already called). Each event may only be finished once.
        """
        final_status = 'Completed' if success else 'Failed'
        with SessionLocal() as db:
            event = db.query(EventLogDetails).filter(
                EventLogDetails.event_id == self.event_id
            ).first()
            if not event:
                raise RuntimeError(
                    f"Cannot finish event '{self.event_id}': event not found "
                    "in event_log_details. Call create_event() first."
                )
            if event.end_time is not None:
                raise RuntimeError(
                    f"Cannot finish event '{self.event_id}': the event already "
                    f"has an end time ({event.end_time.isoformat()})."
                )
            event.status = final_status
            event.end_time = datetime.datetime.now()
            event.error_message = _format_error_message(error_message)
            db.commit()

    def create_job(self, action, stage=None):
        """Create a job under this event and mark it as running.

        Generates a new job ID, verifies no other job is currently in
        progress for this event, and inserts a job_log_details row with
        status 'Running', the given ``stage``, and the event's
        ``datasource_id``. Jobs for a single event never run in parallel.

        Args:
            action (str): Free-text description of the work the job performs
                (e.g. 'Extracting raw records').
            stage (str | None): Structured stage of the job: 'extract',
                'bronze_load', or 'silver_transform'. None only for rows
                predating the stage column.

        Returns:
            str: The newly generated job ID.

        Raises:
            RuntimeError: If the event does not exist in event_log_details
                (call ``create_event()`` first), or if the event already has
                a job in progress (a row with a start time and no end time).
        """
        with SessionLocal() as db:
            event = db.query(EventLogDetails).filter(
                EventLogDetails.event_id == self.event_id
            ).first()
            if not event:
                raise RuntimeError(
                    f"Cannot create job for event '{self.event_id}': the event "
                    "does not exist in event_log_details. Call create_event() first."
                )
            in_progress = db.query(JobLogDetails).filter(
                JobLogDetails.event_id == self.event_id,
                JobLogDetails.end_time.is_(None)
            ).first()
            if in_progress:
                raise RuntimeError(
                    f"Cannot create job for event '{self.event_id}': job "
                    f"'{in_progress.job_id}' ({in_progress.action}) is still "
                    "in progress. Jobs for the same event may not run in parallel."
                )
            job_id = str(uuid.uuid4())
            log = JobLogDetails(
                job_id=job_id,
                event_id=self.event_id,
                action=action,
                stage=stage,
                datasource_id=event.datasource_id,
                status='Running',
                start_time=datetime.datetime.now()
            )
            db.add(log)
            db.commit()
        return job_id

    def finish_job(self, job_id, success, record_count=None, error_message=None):
        """Mark a job as Completed or Failed and stamp its end time.

        Args:
            job_id (str): ID of the job to finish, as returned by
                ``create_job()``.
            success (bool): True marks the job 'Completed'; False marks it
                'Failed'.
            record_count (int | None): Records processed by the job
                (extracted / written to bronze / silver rows inserted or
                updated); persisted as given on success. None leaves the
                column NULL.
            error_message (str | BaseException | None): Why the job failed,
                or a note on a successful job (e.g. ``bad_rows=3``); stored
                truncated to 2000 chars.

        Returns:
            None.

        Raises:
            RuntimeError: If no job with this ID exists in job_log_details,
                or if the job is already finished (has an end time). Each job
                may only be finished once.
        """
        final_status = 'Completed' if success else 'Failed'
        with SessionLocal() as db:
            job = db.query(JobLogDetails).filter(
                JobLogDetails.job_id == job_id
            ).first()
            if not job:
                raise RuntimeError(
                    f"Cannot finish job '{job_id}': job not found in "
                    "job_log_details."
                )
            if job.end_time is not None:
                raise RuntimeError(
                    f"Cannot finish job '{job_id}': the job is already "
                    f"finished with status '{job.status}'."
                )
            job.status = final_status
            job.end_time = datetime.datetime.now()
            if record_count is not None:
                job.record_count = record_count
            if error_message is not None:
                job.error_message = _format_error_message(error_message)
            db.commit()

    @contextmanager
    def job(self, stage, action=None):
        """Run a block of work as a job, handling its lifecycle automatically.

        Creates a job (status 'Running') on entry, then marks it 'Completed'
        when the block exits cleanly or 'Failed' and re-raises when the block
        raises. Because a failed block aborts the caller, jobs for later
        stages are never created, leaving an accurate audit trail.

        Args:
            stage (str): Structured stage of the job: 'extract',
                'bronze_load', or 'silver_transform'.
            action (str | None): Free-text description of the work; defaults
                to the stage name.

        Yields:
            JobHandle: Handle exposing ``job_id`` (to key bronze objects and
            silver lineage) and settable ``record_count`` and
            ``error_message`` (persisted when the block exits cleanly).

        Raises:
            RuntimeError: Propagates any error from the block body after
                marking the job 'Failed' with its error message. May also
                raise from create_job() (event missing, or a job already in
                progress) or finish_job() (job already finished) on
                lifecycle misuse.
        """
        job_id = self.create_job(action=action or stage, stage=stage)
        handle = JobHandle(job_id)
        try:
            yield handle
        except Exception as e:
            self.finish_job(job_id, success=False, error_message=e)
            raise
        self.finish_job(
            job_id, success=True, record_count=handle.record_count, error_message=handle.error_message
        )
