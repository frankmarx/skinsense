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
