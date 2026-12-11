"""
Links into the CloudWatch console for a consumer Lambda invocation's logs.
"""
import datetime
import os
from urllib.parse import quote

# Margin around a manager's start and end time, so the window also shows
# the invocation's START line (before the claim) and END/REPORT lines
# (after the manager finishes).
LOG_WINDOW_MARGIN = datetime.timedelta(seconds=30)


def _console_escape(value: str) -> str:
    """
    The console's '#logsV2:' fragment double-encodes: URL-encode, then
    write each '%' as '$25' (so '/' becomes '$252F').
    """
    return quote(value, safe='').replace('%', '$25')


def _epoch_ms(value: datetime.datetime) -> int:
    # Run times are naive; the Lambda that wrote them runs in UTC.
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return int(value.timestamp() * 1000)


def cloudwatch_log_url(
    log_group: str | None,
    log_stream: str | None,
    start_time: datetime.datetime | None = None,
    end_time: datetime.datetime | None = None,
    region: str | None = None,
) -> str | None:
    """
    Returns a CloudWatch console URL for one log stream, narrowed to
    [start_time, end_time] plus a margin (open-ended while still running),
    or None when the group or stream is unknown.
    """
    if not log_group or not log_stream:
        return None
    region = region or os.environ.get('AWS_REGION') or 'us-east-1'
    fragment = (
        f"logsV2:log-groups/log-group/{_console_escape(log_group)}"
        f"/log-events/{_console_escape(log_stream)}"
    )
    query = []
    if start_time is not None:
        query.append(f"start={_epoch_ms(start_time - LOG_WINDOW_MARGIN)}")
    if end_time is not None:
        query.append(f"end={_epoch_ms(end_time + LOG_WINDOW_MARGIN)}")
    if query:
        fragment += _console_escape('?' + '&'.join(query))
    return f"https://{region}.console.aws.amazon.com/cloudwatch/home?region={region}#{fragment}"


# Live log tailing for the pipeline health page (GET /logs/managers/{id}).
#
# GetLogEvents with startFromHead=True and nextForwardToken is CloudWatch's
# tailing pattern: the forward token marks a position in the stream, and
# when it comes back unchanged the stream has no more events yet. Calling
# again later with the same token returns whatever was written since.
# StartLiveTail streams over HTTP/2 and doesn't fit API Gateway + Lambda,
# so the page polls instead.

# Most log events returned in one response, and most GetLogEvents pages
# read for it, so one poll stays small and fast.
MAX_LOG_LINES = 1000
MAX_LOG_PAGES = 10


def fetch_log_lines(
    log_group: str,
    log_stream: str,
    start_time: datetime.datetime | None = None,
    end_time: datetime.datetime | None = None,
    next_token: str | None = None,
    client=None,
) -> dict:
    """
    Reads one consumer Lambda invocation's log lines, oldest first.

    Without ``next_token``, reads from ``start_time`` (minus
    LOG_WINDOW_MARGIN, so the invocation's START line is included). With
    it, continues from where the previous call stopped. ``end_time`` (plus
    the margin) bounds a finished run so the next invocation in the same
    stream doesn't leak in; leave it None while the run is going.

    Returns ``{"lines": [{"timestamp": <epoch ms>, "message": str}],
    "next_token": str | None}``. Pass ``next_token`` back on the next call
    to get only newer lines. At most MAX_LOG_LINES lines per call; when a
    run has more, the next call picks up the rest.
    """
    if client is None:
        import boto3  # Deferred: only this route needs the logs client.
        client = boto3.client('logs')

    params = {
        'logGroupName': log_group,
        'logStreamName': log_stream,
        'startFromHead': True,
    }
    if next_token:
        params['nextToken'] = next_token
    elif start_time is not None:
        params['startTime'] = _epoch_ms(start_time - LOG_WINDOW_MARGIN)
    if end_time is not None:
        params['endTime'] = _epoch_ms(end_time + LOG_WINDOW_MARGIN)

    lines = []
    token = next_token
    for _ in range(MAX_LOG_PAGES):
        params['limit'] = MAX_LOG_LINES - len(lines)
        response = client.get_log_events(**params)
        lines.extend(
            {'timestamp': event['timestamp'], 'message': event['message'].rstrip('\n')}
            for event in response.get('events', [])
        )
        new_token = response.get('nextForwardToken')
        # An unchanged token means the end of the stream (for now).
        if not new_token or new_token == token:
            break
        token = new_token
        params['nextToken'] = token
        if len(lines) >= MAX_LOG_LINES:
            break
    return {'lines': lines, 'next_token': token}
