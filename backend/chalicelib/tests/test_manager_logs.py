"""
Live log tailing for the pipeline health page: fetch_log_lines against a
fake CloudWatch Logs client, and GET /logs/managers/{manager_id} with the
database lookup patched out. No database or AWS.
"""
import datetime
import uuid
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from botocore.exceptions import ClientError

from chalicelib.routes.admin import get_manager_logs_handler
from chalicelib.utils.cloudwatch import LOG_WINDOW_MARGIN, MAX_LOG_LINES, fetch_log_lines

GROUP = '/aws/lambda/skinsense-backend-dev-sqs-consumer'
STREAM = '2026/12/08/[$LATEST]0123abcd'
START = datetime.datetime(2026, 12, 8, 12, 0, 0)
END = datetime.datetime(2026, 12, 8, 12, 5, 0)
ADMIN_CONTEXT = {'authorizer': {'claims': {'cognito:groups': 'admin'}}}


def _ms(value):
    return int(value.replace(tzinfo=datetime.timezone.utc).timestamp() * 1000)


class FakeLogsClient:
    """
    Mimics GetLogEvents with startFromHead=True: each call returns up to
    `limit` events after the token's position, and a forward token for the
    new position (unchanged when nothing is left).
    """

    def __init__(self, messages, page_size=None):
        self.events = [{'timestamp': 1000 + i, 'message': f'{m}\n'} for i, m in enumerate(messages)]
        self.page_size = page_size
        self.calls = []

    def get_log_events(self, **params):
        self.calls.append(dict(params))
        position = int(params['nextToken'].split('/')[1]) if 'nextToken' in params else 0
        size = min(params['limit'], self.page_size or params['limit'])
        page = self.events[position:position + size]
        return {'events': page, 'nextForwardToken': f'f/{position + len(page)}'}


def test_first_call_reads_from_start_minus_margin_and_strips_newlines():
    client = FakeLogsClient(['START', 'hello'])

    result = fetch_log_lines(GROUP, STREAM, START, None, client=client)

    assert result == {
        'lines': [{'timestamp': 1000, 'message': 'START'}, {'timestamp': 1001, 'message': 'hello'}],
        'next_token': 'f/2',
    }
    first = client.calls[0]
    assert first['startTime'] == _ms(START - LOG_WINDOW_MARGIN)
    assert first['startFromHead'] is True
    assert 'endTime' not in first  # still running: open-ended


def test_next_token_returns_only_new_lines():
    client = FakeLogsClient(['a', 'b'])
    first = fetch_log_lines(GROUP, STREAM, START, client=client)
    client.events.append({'timestamp': 2000, 'message': 'c\n'})

    second = fetch_log_lines(GROUP, STREAM, START, next_token=first['next_token'], client=client)

    assert [line['message'] for line in second['lines']] == ['c']
    assert second['next_token'] == 'f/3'
    assert 'startTime' not in client.calls[-1]


def test_no_new_lines_keeps_the_token():
    client = FakeLogsClient(['a'])

    result = fetch_log_lines(GROUP, STREAM, START, next_token='f/1', client=client)

    assert result == {'lines': [], 'next_token': 'f/1'}
    assert len(client.calls) == 1


def test_reads_several_pages_up_to_the_line_cap():
    client = FakeLogsClient([str(i) for i in range(MAX_LOG_LINES + 50)], page_size=300)

    result = fetch_log_lines(GROUP, STREAM, START, client=client)

    assert len(result['lines']) == MAX_LOG_LINES
    assert result['next_token'] == f'f/{MAX_LOG_LINES}'
    rest = fetch_log_lines(GROUP, STREAM, START, next_token=result['next_token'], client=client)
    assert len(rest['lines']) == 50


def test_finished_run_is_bounded_by_end_plus_margin():
    client = FakeLogsClient(['a'])

    fetch_log_lines(GROUP, STREAM, START, END, client=client)

    assert client.calls[0]['endTime'] == _ms(END + LOG_WINDOW_MARGIN)


# --- GET /logs/managers/{manager_id} ---------------------------------------

MANAGER_ID = str(uuid.uuid4())


def _manager(**overrides):
    fields = dict(status='Running', log_group=GROUP, log_stream=STREAM, start_time=START, end_time=None)
    fields.update(overrides)
    return SimpleNamespace(**fields)


def _app(query=None, context=ADMIN_CONTEXT):
    return SimpleNamespace(current_request=SimpleNamespace(query_params=query, context=context))


@contextmanager
def _db_returning(manager):
    session = SimpleNamespace(query=lambda *_: SimpleNamespace(
        filter=lambda *_: SimpleNamespace(one_or_none=lambda: manager)
    ))

    @contextmanager
    def session_local():
        yield session

    with patch('chalicelib.routes.admin.SessionLocal', session_local):
        yield


def test_route_returns_lines_and_token_for_a_running_manager():
    with _db_returning(_manager()), patch(
        'chalicelib.routes.admin.fetch_log_lines',
        return_value={'lines': [{'timestamp': 1, 'message': 'hi'}], 'next_token': 'f/1'},
    ) as fetch:
        response = get_manager_logs_handler(_app({'next_token': 'f/0'}), MANAGER_ID)

    assert response.status_code == 200
    assert response.body['status'] == 'Running'
    assert response.body['lines'] == [{'timestamp': 1, 'message': 'hi'}]
    assert response.body['next_token'] == 'f/1'
    assert response.body['cloudwatch_url'].startswith('https://')
    fetch.assert_called_once_with(GROUP, STREAM, START, None, 'f/0')


def test_route_bounds_a_finished_manager_by_its_end_time():
    with _db_returning(_manager(status='Completed', end_time=END)), patch(
        'chalicelib.routes.admin.fetch_log_lines', return_value={'lines': [], 'next_token': 'f/0'},
    ) as fetch:
        get_manager_logs_handler(_app(), MANAGER_ID)

    fetch.assert_called_once_with(GROUP, STREAM, START, END, None)


def test_route_returns_no_lines_before_a_consumer_claims_the_manager():
    with _db_returning(_manager(status='Queued', log_group=None, log_stream=None)), patch(
        'chalicelib.routes.admin.fetch_log_lines',
    ) as fetch:
        response = get_manager_logs_handler(_app(), MANAGER_ID)

    assert response.status_code == 200
    assert (response.body['lines'], response.body['next_token']) == ([], None)
    fetch.assert_not_called()


def test_route_rejects_a_bad_id_and_an_unknown_manager():
    assert get_manager_logs_handler(_app(), 'not-a-uuid').status_code == 400
    with _db_returning(None):
        assert get_manager_logs_handler(_app(), MANAGER_ID).status_code == 404


def test_route_reports_cloudwatch_errors_as_502():
    error = ClientError({'Error': {'Code': 'AccessDeniedException', 'Message': 'no'}}, 'GetLogEvents')
    with _db_returning(_manager()), patch('chalicelib.routes.admin.fetch_log_lines', side_effect=error):
        response = get_manager_logs_handler(_app(), MANAGER_ID)

    assert response.status_code == 502
    assert 'AccessDeniedException' in response.body['message']


def test_route_requires_the_admin_group():
    app = _app(context={'authorizer': {'claims': {'cognito:groups': 'viewers'}}})
    with patch('chalicelib.routes.admin.fetch_log_lines') as fetch:
        assert get_manager_logs_handler(app, MANAGER_ID).status_code == 403
    fetch.assert_not_called()
