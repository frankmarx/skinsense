"""
CloudWatch console links for a manager's consumer Lambda logs, and the
consumer recording where it logs. No database or AWS.
"""
import datetime
import json
from types import SimpleNamespace
from unittest.mock import patch

from chalicelib.orchestration.sqs_consumption import sqs_consumer_logic
from chalicelib.tests.pipeline_test_utils import FakeSqsRecord
from chalicelib.utils.cloudwatch import cloudwatch_log_url

GROUP = '/aws/lambda/skinsense-backend-dev-sqs-consumer'
STREAM = '2026/12/08/[$LATEST]0123abcd'
BASE = (
    'https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1'
    '#logsV2:log-groups/log-group/$252Faws$252Flambda$252Fskinsense-backend-dev-sqs-consumer'
    '/log-events/2026$252F12$252F08$252F$255B$2524LATEST$255D0123abcd'
)


def test_url_is_none_without_group_or_stream():
    assert cloudwatch_log_url(None, STREAM) is None
    assert cloudwatch_log_url(GROUP, None) is None


def test_url_points_at_stream():
    assert cloudwatch_log_url(GROUP, STREAM, region='us-east-1') == BASE


def test_url_narrows_to_run_window_with_margin():
    start = datetime.datetime(2026, 12, 8, 12, 0, 0)
    end = datetime.datetime(2026, 12, 8, 12, 5, 0)
    start_ms = int(datetime.datetime(2026, 12, 8, 11, 59, 30, tzinfo=datetime.timezone.utc).timestamp() * 1000)
    end_ms = int(datetime.datetime(2026, 12, 8, 12, 5, 30, tzinfo=datetime.timezone.utc).timestamp() * 1000)
    assert cloudwatch_log_url(GROUP, STREAM, start, end, region='us-east-1') == (
        f'{BASE}$253Fstart$253D{start_ms}$2526end$253D{end_ms}'
    )


def test_url_is_open_ended_while_running():
    start = datetime.datetime(2026, 12, 8, 12, 0, 0)
    assert '$2526end' not in cloudwatch_log_url(GROUP, STREAM, start, None, region='us-east-1')


class _FakeSqsEvent(list):
    """A list of records with a Lambda context, like Chalice's SQSEvent."""

    def __init__(self, records, context):
        super().__init__(records)
        self.context = context


def test_consumer_records_log_location_when_claiming():
    context = SimpleNamespace(log_group_name=GROUP, log_stream_name=STREAM, aws_request_id='req-1')
    event = _FakeSqsEvent([FakeSqsRecord(json.dumps({'manager_id': 'm-1', 'manager_name': 'x'}))], context)
    with patch('chalicelib.orchestration.run_logger.claim_manager', return_value='missing') as claim:
        sqs_consumer_logic(event)
    claim.assert_called_once_with('m-1', log_group=GROUP, log_stream=STREAM, lambda_request_id='req-1')
