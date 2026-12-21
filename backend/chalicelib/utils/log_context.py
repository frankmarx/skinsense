"""
Context for the app's text log lines (the 'chalice' logger).

Every line logged while an operation runs is stamped with its op ID (a
line in a job but outside any operation gets the job ID instead), and every
line inside a ``log_step`` gets the step's name, without any change to the
``logger.info`` calls themselves:

    [op=0f21740e] [Item Master Sync] Waiting for item_master lock.

The op ID leads to its job and manager in the run-log tables, so the job ID
is left off lines that have one.

IDs are shortened to their first 8 characters, enough to find a run in
CloudWatch (``filter @message like /op=0f21740e/``); the full IDs are in
the run-log tables. The stamps are added by a filter on the 'chalice'
logger, so they work the same in Lambda (whatever handler the runtime
installs) and locally.

The runner binds the job ID (``runner.run_job``) and ``run_logger.operation``
binds the op ID. State lives in context variables, so it never leaks
between runs.
"""
import contextvars
import logging
from contextlib import contextmanager

LOGGER_NAME = 'chalice'
SHORT_ID_LENGTH = 8

_ids: contextvars.ContextVar[dict] = contextvars.ContextVar('log_ids', default={})
_steps: contextvars.ContextVar[tuple] = contextvars.ContextVar('log_steps', default=())


def _prefix() -> str:
    parts = []
    ids = _ids.get()
    # The most specific ID only: op when bound, else job.
    for key in ('op', 'job'):
        if key in ids:
            parts.append(f"[{key}={str(ids[key])[:SHORT_ID_LENGTH]}]")
            break
    parts.extend(f"[{step}]" for step in _steps.get())
    return ' '.join(parts)


class LogContextFilter(logging.Filter):
    """Prepends the current ID stamps and step names to each record."""

    def filter(self, record: logging.LogRecord) -> bool:
        prefix = _prefix()
        if prefix and not getattr(record, '_log_context_applied', False):
            record.msg = f"{prefix} {record.getMessage()}"
            record.args = None
            record._log_context_applied = True
        return True


def install() -> None:
    """Adds the filter to the 'chalice' logger once."""
    logger = logging.getLogger(LOGGER_NAME)
    if not any(isinstance(f, LogContextFilter) for f in logger.filters):
        logger.addFilter(LogContextFilter())


@contextmanager
def bind(**ids):
    """Stamps lines logged inside the block with these IDs (e.g. job_id=...).
    Keys are shown without a trailing ``_id``: ``job=1173e167``."""
    labels = {key.removesuffix('_id'): value for key, value in ids.items() if value is not None}
    token = _ids.set({**_ids.get(), **labels})
    try:
        yield
    finally:
        _ids.reset(token)


@contextmanager
def log_step(name: str):
    """
    Wraps a named step (finer than an operation, e.g. "Item Master Sync"):
    logs "Starting <name>." and "Finished <name>.", and prefixes every line
    inside with ``[<name>]``. If the block raises, logs "Failed <name>:
    <error>" instead of Finished and re-raises.
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.info(f"Starting {name}.")
    token = _steps.set(_steps.get() + (name,))
    try:
        yield
    except BaseException as e:
        _steps.reset(token)
        logger.error(f"Failed {name}: {e or type(e).__name__}")
        raise
    _steps.reset(token)
    logger.info(f"Finished {name}.")


install()
