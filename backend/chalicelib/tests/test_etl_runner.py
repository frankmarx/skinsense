"""
Tests for run_etl_event's stage handling: extract-only connection tests
and the import-time validation of each event definition's stages.
"""
from unittest.mock import patch

import pytest

from chalicelib.etl.feed_etl import FeedETL
from chalicelib.models import JobLogDetails
from chalicelib.orchestration.event_logger import EventLogger
from chalicelib.orchestration.event_definitions import EventDefinition
from chalicelib.orchestration.runner import run_event, validate_event_definition


@pytest.mark.parametrize('event_type, patch_target, payload, count', [
    ('etl_csfloat_test_connection',
     'chalicelib.etl.csfloat.item_listings.get_item_listings',
     [{'market_hash_name': 'a'}, {'market_hash_name': 'b'}], 2),
    ('etl_market_csgo_test_connection',
     'chalicelib.etl.market_csgo.item_listing_details.get_full_export_index',
     {'items': ['a.json'], 'format': []}, 1),
])
def test_connection_event_runs_extract_only(db_session, event_type, patch_target, payload, count):
    """A connection test runs the data ETL's extract only: one job, no bronze or silver."""
    event_logger = EventLogger(event_type=event_type, source='test')
    event_logger.create_event()

    with patch(patch_target, return_value=payload):
        result = run_event(event_logger, event_type)

    assert result['stages'] == {'extract': count}
    jobs = db_session.query(JobLogDetails).filter(
        JobLogDetails.event_id == event_logger.event_id
    ).all()
    assert [(job.stage, job.status, job.record_count) for job in jobs] == [
        ('extract', 'Completed', count),
    ]


def test_connection_event_failure_fails_extract_job(db_session):
    """A failed connection marks the extract job Failed and raises."""
    event_logger = EventLogger(event_type='etl_csfloat_test_connection', source='test')
    event_logger.create_event()

    with patch(
        'chalicelib.etl.csfloat.item_listings.get_item_listings',
        side_effect=RuntimeError('simulated failure'),
    ), pytest.raises(RuntimeError, match='simulated failure'):
        run_event(event_logger, 'etl_csfloat_test_connection')

    jobs = db_session.query(JobLogDetails).filter(
        JobLogDetails.event_id == event_logger.event_id
    ).all()
    assert [(job.stage, job.status) for job in jobs] == [('extract', 'Failed')]


class _ExtractOnlyETL(FeedETL):
    def extract(self, **params):
        return []


def _definition(stages):
    return EventDefinition(
        event_type='x', datasource_id=1,
        etl_cls=_ExtractOnlyETL, stages=stages,
    )


@pytest.mark.parametrize('stages', [
    (),
    ('bronze_load',),
    ('extract', 'silver_transform'),
])
def test_stages_must_be_a_prefix_of_etl_stages(stages):
    with pytest.raises(RuntimeError, match='prefix'):
        validate_event_definition(_definition(stages))


def test_stages_must_be_implemented_by_etl_class():
    with pytest.raises(RuntimeError, match='does not implement'):
        validate_event_definition(_definition(('extract', 'bronze_load')))


def test_extract_only_definition_is_valid():
    validate_event_definition(_definition(('extract',)))
