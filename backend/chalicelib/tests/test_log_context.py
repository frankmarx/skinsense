"""
Tests for chalicelib.utils.log_context: ID stamps and named steps on the
'chalice' logger's lines (no database).
"""
import logging

import pytest

from chalicelib.utils.log_context import bind, log_step

logger = logging.getLogger('chalice')


@pytest.fixture
def records(caplog):
    caplog.set_level(logging.INFO, logger='chalice')
    return caplog


def _messages(caplog):
    return [record.getMessage() for record in caplog.records]


def test_lines_outside_a_run_are_unchanged(records):
    logger.info("plain %s", "line")
    assert _messages(records) == ["plain line"]


def test_bound_ids_are_shortened_and_nested(records):
    with bind(job_id="1173e167-5575-4595-86ca-4f0d52248c9a"):
        with bind(op_id="0f21740e-ef88-4c18-bc4d-03bb41bc1fb4"):
            logger.info("inside")
        logger.info("job only")
    logger.info("after")
    assert _messages(records) == [
        "[job=1173e167 op=0f21740e] inside",
        "[job=1173e167] job only",
        "after",
    ]


def test_log_step_wraps_and_prefixes(records):
    with bind(op_id="0f21740e-ef88"):
        with log_step("Item Master Sync"):
            logger.info("Waiting for item_master lock.")
    assert _messages(records) == [
        "[op=0f21740e] Starting Item Master Sync.",
        "[op=0f21740e] [Item Master Sync] Waiting for item_master lock.",
        "[op=0f21740e] Finished Item Master Sync.",
    ]


def test_log_step_logs_failure_and_reraises(records):
    with pytest.raises(ValueError):
        with log_step("Parent Item Link"):
            raise ValueError("boom")
    assert _messages(records) == ["Starting Parent Item Link.", "Failed Parent Item Link: boom"]
    assert records.records[-1].levelname == "ERROR"
