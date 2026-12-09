"""
Tests for the import-time validation of jobs, managers and schedules
(chalicelib.orchestration.runner), and for how schedules are registered
with Chalice.
"""
from unittest.mock import patch

import pytest
from chalice import Chalice

from chalicelib.etl.feed_etl import FeedETL
from chalicelib.orchestration.definitions import (
    JOB_DEFINITIONS,
    MANAGERS,
    SCHEDULES,
    JobDefinition,
    Schedule,
)
from chalicelib.orchestration.enqueue import register_schedules
from chalicelib.orchestration.runner import (
    validate_job_definition,
    validate_job_definitions,
    validate_managers,
    validate_schedules,
)


class _ExtractOnlyETL(FeedETL):
    def extract(self, **params):
        return []


def _job(stages=('extract',), required_params=()):
    return JobDefinition(datasource_id=1, etl_cls=_ExtractOnlyETL, stages=stages, required_params=required_params)


def test_real_definitions_are_valid():
    validate_job_definitions(JOB_DEFINITIONS)
    validate_managers(MANAGERS, JOB_DEFINITIONS)
    validate_schedules(SCHEDULES, MANAGERS)


@pytest.mark.parametrize('stages', [
    (),
    ('bronze_load',),
    ('extract', 'silver_transform'),
])
def test_stages_must_be_a_prefix_of_etl_stages(stages):
    with pytest.raises(RuntimeError, match='prefix'):
        validate_job_definition('x_job', _job(stages))


def test_stages_must_be_implemented_by_etl_class():
    with pytest.raises(RuntimeError, match='does not implement'):
        validate_job_definition('x_job', _job(('extract', 'bronze_load')))


def test_extract_only_definition_is_valid():
    validate_job_definition('x_job', _job(('extract',)))


def test_job_name_must_be_snake_case():
    with pytest.raises(RuntimeError, match='snake_case'):
        validate_job_definition('X-Job', _job())


@pytest.mark.parametrize('managers, match', [
    ({'load_x': ('missing_job',)}, 'unknown job'),
    ({'load_x': ('a_job', 'a_job')}, 'more than once'),
    ({'load_x': ()}, 'no jobs'),
    ({'load_x': ('param_job',)}, 'required params'),
    ({'Load_X': ('a_job',)}, 'snake_case'),
])
def test_invalid_managers_fail_validation(managers, match):
    jobs = {'a_job': _job(), 'param_job': _job(required_params=('market_hash_names',))}
    with pytest.raises(RuntimeError, match=match):
        validate_managers(managers, jobs)


@pytest.mark.parametrize('schedules, match', [
    ({'daily': Schedule(cron='cron(0 6 * * ? *)', managers=('missing',))}, 'unknown manager'),
    ({'daily': Schedule(cron='cron(0 6 * * ? *)', managers=('load_x', 'load_x'))}, 'more than once'),
    ({'daily': Schedule(cron='cron(0 6 * * ? *)', managers=())}, 'no managers'),
    ({'daily': Schedule(cron='rate(1 day)', managers=('load_x',))}, 'cron'),
    ({'Daily': Schedule(cron='cron(0 6 * * ? *)', managers=('load_x',))}, 'snake_case'),
])
def test_invalid_schedules_fail_validation(schedules, match):
    with pytest.raises(RuntimeError, match=match):
        validate_schedules(schedules, {'load_x': ('a_job',)})


def test_register_schedules_registers_only_enabled_schedules():
    """
    Each enabled schedule becomes a Chalice scheduled Lambda named
    scheduler_<schedule> whose handler string is app.scheduler_<schedule>
    (app.py exposes the returned handlers as module-level names). A
    disabled schedule gets no Lambda or rule.
    """
    schedules = {
        'on_daily': Schedule(cron='cron(0 6 * * ? *)', managers=('load_skinport',)),
        'off_daily': Schedule(cron='cron(0 7 * * ? *)', managers=('load_skinport',), enabled=False),
    }
    app = Chalice('test')
    with patch.dict(SCHEDULES, schedules, clear=True):
        handlers = register_schedules(app)

    assert set(handlers) == {'scheduler_on_daily'}
    [source] = app.event_sources
    assert (source.name, source.handler_string, source.schedule_expression) == (
        'scheduler_on_daily', 'app.scheduler_on_daily', 'cron(0 6 * * ? *)',
    )


def test_once_daily_is_disabled_for_now():
    """once_daily is manual-only until the pipeline is verified on prod."""
    assert SCHEDULES['once_daily'].enabled is False
    assert register_schedules(Chalice('test')) == {}
