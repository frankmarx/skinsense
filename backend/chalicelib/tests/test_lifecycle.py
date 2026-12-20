"""
End-to-end run lifecycle tests: dispatch -> SQS consumer -> event, manager,
job and operation rows.

Uses fake ETLs (no network, no S3) registered into JOB_DEFINITIONS and
MANAGERS for the duration of each test. The database is the local test
Postgres (make test-local). Assertions are scoped to the IDs each test creates.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/test_lifecycle.py -v
"""
import uuid
from unittest.mock import patch

import pytest

from chalicelib.datasources import DatasourceInfo
from chalicelib.etl.feed_etl import FeedETL
from chalicelib.models import (
    EventLogDetails,
    JobLogDetails,
    ManagerLogDetails,
    OperationLogDetails,
)
from chalicelib.orchestration import run_logger
from chalicelib.orchestration.definitions import (
    JOB_DEFINITIONS,
    MANAGERS,
    SCHEDULES,
    JobDefinition,
    Schedule,
)
from chalicelib.orchestration.enqueue import _dispatch, dispatch_manager
from chalicelib.tests.pipeline_test_utils import consume_for_test, dispatch_for_test

_real_create_event = run_logger.create_event

# Jobs run, in order, across a test (reset by the fixture).
RUN_ORDER: list[str] = []
# op_id each fake silver_transform was handed.
SILVER_OP_IDS: list[str] = []


def _fake_datasource(datasource_id: str) -> DatasourceInfo:
    return DatasourceInfo(datasource_id=datasource_id, slug='fake', name='Fake', url='https://example.com')


class _FullETL(FeedETL):
    """extract -> bronze_load -> silver_transform, recording its run."""

    name = 'fake_full'
    datasource = _fake_datasource('1')

    def extract(self, **params):
        RUN_ORDER.append(self.name)
        return [1, 2, 3]

    def bronze_load(self, raw_data, op_id):
        return len(raw_data)

    def silver_transform(self, op_id, **params):
        SILVER_OP_IDS.append(str(op_id))
        self.note_bad_rows(0)
        return 2


class _SecondETL(_FullETL):
    name = 'fake_second'
    datasource = _fake_datasource('2')


class _FailingETL(FeedETL):
    name = 'fake_failing'
    datasource = _fake_datasource('3')

    def extract(self, **params):
        RUN_ORDER.append(self.name)
        raise RuntimeError('simulated extract failure')


FAKE_JOBS = {
    'fake_full': JobDefinition(etl_cls=_FullETL),
    'fake_second': JobDefinition(etl_cls=_SecondETL),
    'fake_failing': JobDefinition(etl_cls=_FailingETL, stages=('extract',)),
    'fake_needs_names': JobDefinition(
        etl_cls=_FullETL, required_params=('market_hash_names',)
    ),
}
FAKE_MANAGERS = {
    'load_fake_ok': ('fake_full', 'fake_second'),
    'load_fake_broken': ('fake_failing', 'fake_full', 'fake_second'),
}


@pytest.fixture(autouse=True)
def fake_definitions():
    RUN_ORDER.clear()
    SILVER_OP_IDS.clear()
    with patch.dict(JOB_DEFINITIONS, FAKE_JOBS), patch.dict(MANAGERS, FAKE_MANAGERS):
        yield


def _status(managers):
    return run_logger.event_status([m.status for m in managers])


def _rows(db_session, event_id):
    """(event, managers, {manager_id: jobs}, {job_id: operations}) for an event."""
    db_session.expire_all()
    event = db_session.query(EventLogDetails).filter(EventLogDetails.event_id == event_id).one()
    managers = db_session.query(ManagerLogDetails).filter(
        ManagerLogDetails.event_id == event_id
    ).order_by(ManagerLogDetails.position).all()
    jobs, operations = {}, {}
    for manager in managers:
        jobs[manager.manager_id] = db_session.query(JobLogDetails).filter(
            JobLogDetails.manager_id == manager.manager_id
        ).order_by(JobLogDetails.position).all()
        for job in jobs[manager.manager_id]:
            operations[job.job_id] = db_session.query(OperationLogDetails).filter(
                OperationLogDetails.job_id == job.job_id
            ).order_by(OperationLogDetails.start_time, OperationLogDetails.id).all()
    return event, managers, jobs, operations


def test_manager_runs_jobs_in_order_and_completes(db_session):
    event_id, messages = dispatch_for_test('manager', 'load_fake_ok')
    assert [m['jobs'] for m in messages] == [['fake_full', 'fake_second']]

    consume_for_test(messages)

    event, managers, jobs, operations = _rows(db_session, event_id)
    assert (event.source, event.event_name) == ('manual', 'load_fake_ok')
    assert _status(managers) == 'Completed'
    assert [(m.manager_name, m.status) for m in managers] == [('load_fake_ok', 'Completed')]
    manager_jobs = jobs[managers[0].manager_id]
    assert [(j.job_name, j.position, j.status, j.datasource_id) for j in manager_jobs] == [
        ('fake_full', 0, 'Completed', 1),
        ('fake_second', 1, 'Completed', 2),
    ]
    assert RUN_ORDER == ['fake_full', 'fake_second']

    first_ops = operations[manager_jobs[0].job_id]
    assert [(o.stage, o.status, o.record_count, o.error_message) for o in first_ops] == [
        ('extract', 'Completed', 3, None),
        ('bronze_load', 'Completed', 3, None),
        ('silver_transform', 'Completed', 2, 'bad_rows=0'),
    ]
    # Silver gets the bronze_load operation's ID (lineage).
    assert SILVER_OP_IDS[0] == str(first_ops[1].op_id)


def test_failed_job_skips_the_rest_of_its_manager_only(db_session):
    """
    A failed job stops its manager (later jobs Skipped, manager Failed);
    another manager in the same event still runs; the event's derived
    status is Failed.
    """
    messages = []
    with patch('chalicelib.orchestration.enqueue.send_to_queue', side_effect=messages.append):
        event_id = _dispatch(
            [('load_fake_broken', list(FAKE_MANAGERS['load_fake_broken'])),
             ('load_fake_ok', list(FAKE_MANAGERS['load_fake_ok']))],
            source='manual', event_name='test_two_managers',
        )
    consume_for_test(messages)

    event, managers, jobs, operations = _rows(db_session, event_id)
    assert [(m.manager_name, m.status) for m in managers] == [
        ('load_fake_broken', 'Failed'), ('load_fake_ok', 'Completed'),
    ]
    assert 'job fake_failing failed: RuntimeError: simulated extract failure' in managers[0].error_message
    broken_jobs = jobs[managers[0].manager_id]
    assert [(j.job_name, j.status) for j in broken_jobs] == [
        ('fake_failing', 'Failed'), ('fake_full', 'Skipped'), ('fake_second', 'Skipped'),
    ]
    assert broken_jobs[1].error_message == 'skipped: fake_failing failed'
    assert [o.stage for o in operations[broken_jobs[1].job_id]] == []
    assert [(o.stage, o.status) for o in operations[broken_jobs[0].job_id]] == [('extract', 'Failed')]
    assert RUN_ORDER == ['fake_failing', 'fake_full', 'fake_second']  # second manager ran
    assert _status(managers) == 'Failed'


def test_event_status_is_running_until_its_last_manager_ends(db_session):
    messages = []
    with patch('chalicelib.orchestration.enqueue.send_to_queue', side_effect=messages.append):
        event_id = _dispatch(
            [('load_fake_ok', ['fake_full']), ('load_fake_ok', ['fake_second'])],
            source='manual', event_name='test_two_managers',
        )

    consume_for_test(messages[:1])
    _, managers, _, _ = _rows(db_session, event_id)
    assert [m.status for m in managers] == ['Completed', 'Queued']
    assert _status(managers) == 'Running'

    consume_for_test(messages[1:])
    _, managers, _, _ = _rows(db_session, event_id)
    assert _status(managers) == 'Completed'


def test_duplicate_eventbridge_trigger_dispatches_nothing(db_session):
    eventbridge_id = str(uuid.uuid4())
    with patch.dict(SCHEDULES, {'fake_daily': Schedule(cron='cron(0 6 * * ? *)', managers=('load_fake_ok',))}):
        first_id, first_messages = dispatch_for_test('schedule', 'fake_daily', eventbridge_id=eventbridge_id)
        second_id, second_messages = dispatch_for_test('schedule', 'fake_daily', eventbridge_id=eventbridge_id)

    assert first_id == eventbridge_id
    assert len(first_messages) == 1
    assert (second_id, second_messages) == (None, [])
    event, managers, _, _ = _rows(db_session, eventbridge_id)
    assert (event.source, event.event_name) == ('scheduled', 'fake_daily')
    assert len(managers) == 1


def test_once_daily_dispatches_each_manager_with_its_jobs(db_session):
    event_id, messages = dispatch_for_test('schedule', 'once_daily', eventbridge_id=str(uuid.uuid4()))

    assert [(m['manager_name'], m['jobs'], m['params']) for m in messages] == [
        (name, list(MANAGERS[name]), {}) for name in SCHEDULES['once_daily'].managers
    ]
    _, managers, _, _ = _rows(db_session, event_id)
    assert [(m.manager_name, m.position, m.status) for m in managers] == [
        (name, i, 'Queued') for i, name in enumerate(SCHEDULES['once_daily'].managers)
    ]
    # Not consumed: close the rows so they don't linger as Queued.
    for manager in managers:
        run_logger.finish_manager(str(manager.manager_id), success=False, error_message='test: not consumed')


def test_redelivered_finished_manager_is_skipped(db_session):
    event_id, messages = dispatch_for_test('manager', 'load_fake_ok')
    consume_for_test(messages)
    consume_for_test(messages)  # SQS redelivery

    _, managers, jobs, _ = _rows(db_session, event_id)
    assert len(jobs[managers[0].manager_id]) == 2
    assert RUN_ORDER == ['fake_full', 'fake_second']


def test_redelivered_running_manager_is_marked_interrupted_not_rerun(db_session):
    """
    A manager already Running when its message arrives again means the
    first attempt's Lambda died mid-run: it and its unfinished job and
    operation are marked Failed ('interrupted') and nothing re-runs.
    """
    event_id, messages = dispatch_for_test('manager', 'load_fake_ok')
    manager_id = messages[0]['manager_id']
    # Simulate a Lambda that died inside the first job's extract.
    assert run_logger.claim_manager(manager_id) == 'claimed'
    job_id = run_logger.create_job(manager_id, 'fake_full', 0, datasource_id=1)
    run_logger.create_operation(job_id, 'extract', 'Extracting raw records')

    consume_for_test(messages)

    event, managers, jobs, operations = _rows(db_session, event_id)
    assert managers[0].status == 'Failed'
    assert managers[0].error_message.startswith('interrupted')
    assert [(j.job_name, j.status) for j in jobs[managers[0].manager_id]] == [('fake_full', 'Failed')]
    assert [(o.stage, o.status) for o in operations[jobs[managers[0].manager_id][0].job_id]] == [('extract', 'Failed')]
    assert RUN_ORDER == []
    assert _status(managers) == 'Failed'


def test_unknown_manager_message_is_dropped(db_session):
    consume_for_test([{'manager_id': str(uuid.uuid4()), 'manager_name': 'ghost', 'jobs': ['fake_full']}])
    assert RUN_ORDER == []


def test_missing_required_param_fails_the_job_before_any_operation(db_session):
    event_id, messages = dispatch_for_test('job', 'fake_needs_names')
    consume_for_test(messages)

    event, managers, jobs, operations = _rows(db_session, event_id)
    assert managers[0].manager_name == 'manual_fake_needs_names'
    job = jobs[managers[0].manager_id][0]
    assert job.status == 'Failed'
    assert "Missing required param(s) for job 'fake_needs_names': market_hash_names" in job.error_message
    assert operations[job.job_id] == []
    assert _status(managers) == 'Failed'


def test_manual_job_params_are_passed_and_logged(db_session):
    event_id, messages = dispatch_for_test('job', 'fake_needs_names', params={'market_hash_names': ['A']})
    assert messages[0]['params'] == {'market_hash_names': ['A']}
    consume_for_test(messages)

    event, managers, jobs, _ = _rows(db_session, event_id)
    job = jobs[managers[0].manager_id][0]
    assert (job.status, job.params) == ('Completed', {'market_hash_names': ['A']})
    assert _status(managers) == 'Completed'


def test_unknown_job_in_message_fails_the_manager(db_session):
    event_id, messages = dispatch_for_test('manager', 'load_fake_ok')
    messages[0]['jobs'] = ['no_such_job', 'fake_full']
    consume_for_test(messages)

    _, managers, jobs, _ = _rows(db_session, event_id)
    assert [(j.job_name, j.status) for j in jobs[managers[0].manager_id]] == [
        ('no_such_job', 'Failed'), ('fake_full', 'Skipped'),
    ]
    assert managers[0].status == 'Failed'


def test_failed_send_marks_the_managers_failed(db_session):
    """The event row stays (it records what fired); the failure is on its managers."""
    event_ids = []
    with patch('chalicelib.orchestration.enqueue.send_to_queue', side_effect=RuntimeError('SQS down')), \
            patch('chalicelib.orchestration.run_logger.create_event',
                  side_effect=lambda **kw: event_ids.append(_real_create_event(**kw)) or event_ids[-1]), \
            pytest.raises(RuntimeError, match='SQS down'):
        dispatch_manager('load_fake_ok')

    event, managers, _, _ = _rows(db_session, event_ids[0])
    assert event.event_name == 'load_fake_ok'
    assert [m.status for m in managers] == ['Failed']
    assert 'dispatch failed: SQS down' in managers[0].error_message
    assert _status(managers) == 'Failed'
