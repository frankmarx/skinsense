"""Marketplace API clients (one subpackage per datasource)."""

# Timeout for every marketplace HTTP request: (connect, read) seconds.
# requests waits forever by default, so one stalled connection would hold
# the sqs-consumer Lambda until its 15-minute timeout and the manager would
# end as "interrupted" with no error logged. With a timeout the request
# raises, and the job is recorded as Failed with the reason. The read
# timeout is the longest gap between bytes, not the whole download.
REQUEST_TIMEOUT = (10, 60)
