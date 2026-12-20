import logging
from abc import ABC, abstractmethod

from chalicelib.datasources import DatasourceInfo
from chalicelib.storage.bronze_s3 import bronze_key, get_bronze, put_bronze

logger = logging.getLogger('chalice')


class FeedETL(ABC):
    """
    Base class for every ETL: defines its extract, load and transform
    stages. A job (``chalicelib.orchestration.definitions.JobDefinition``)
    runs one ETL; each stage it runs is logged as an operation.

    A subclass sets ``datasource`` (its entry in ``chalicelib.datasources``)
    and ``feed`` (its bronze folder, e.g. ``'item_listings'``). Those two
    give it the default ``bronze_load`` and ``read_bronze``.

    Contract (enforced by the runner in
    ``chalicelib.orchestration.runner.run_job``, which runs only the stages
    listed in the job's ``JobDefinition.stages``):

    - ``extract(**params)`` (always required) returns the raw records
      exactly as the API returned them (list of dicts, or the endpoint's
      raw index document). Only the params the stage needs are declared by
      each ETL. Connection-test jobs run a data ETL with only this stage:
      a successful extract proves the API connection.
    - ``bronze_load(raw_data, op_id)`` writes the raw records to bronze
      (an S3 object or prefix) keyed by the operation's
      ``operation_log_details.op_id`` and returns the number of records written
      (``int``), used as the operation's ``record_count``. The default
      writes the payload verbatim to ``<slug>/<feed>/<op_id>.json.gz`` and
      returns ``count_records``; override it only for a different layout
      (e.g. market.csgo.com's chunked export).
    - ``silver_transform(op_id, **params)`` reads its input back from
      bronze **by the bronze_load operation's ID** (``read_bronze``) — never
      from the in-memory extract payload — and returns the number of silver
      rows inserted or updated (``int``). Lineage columns
      (``ins_op_id``/``upd_op_id``) are stamped with that same operation ID.

    ``silver_transform`` is optional: override it when the job runs it. The
    definitions are checked at import time: every stage a job lists must be
    implemented by its ETL class (``bronze_load`` counts as implemented
    once ``feed`` is set).

    A stage that can meet bad source rows reports how many with
    ``note_bad_rows``; the runner stores that note in the operation's
    ``error_message`` even when the operation succeeds (see ``take_stage_note``).
    """

    datasource: DatasourceInfo | None = None
    feed: str | None = None

    def __init__(self):
        self._stage_note: str | None = None

    @property
    def datasource_id(self) -> str | None:
        """The datasource's ``datasource_id``, stamped on silver rows."""
        return self.datasource.datasource_id if self.datasource else None

    @abstractmethod
    def extract(self, **params):
        """Fetches the raw records. Returns them verbatim (see class docstring)."""
        pass

    def bronze_load(self, raw_data, op_id: str) -> int:
        """
        Writes the extract payload verbatim to
        ``<slug>/<feed>/<op_id>.json.gz``. Re-running the operation overwrites
        the same key, so SQS retries are idempotent. Returns
        ``count_records(raw_data)``.
        """
        if self.datasource is None or self.feed is None:
            raise NotImplementedError(f"{type(self).__name__} does not implement bronze_load")
        count = self.count_records(raw_data)
        uri = put_bronze(self.datasource.slug, self.feed, op_id, raw_data)
        self.log(f"Wrote {count} raw record(s) to bronze: {uri}")
        return count

    def read_bronze(self, op_id: str):
        """The payload the default ``bronze_load`` wrote for ``op_id``."""
        self.log(f"Reading bronze for operation {op_id}")
        return get_bronze(bronze_key(self.datasource.slug, self.feed, op_id))

    def silver_transform(self, op_id: str, **params) -> int:
        """Reads bronze by op_id and upserts silver. Returns rows inserted or updated."""
        raise NotImplementedError(f"{type(self).__name__} does not implement silver_transform")

    @classmethod
    def implements(cls, stage: str) -> bool:
        """True when this class overrides the given stage method."""
        if stage == 'extract':
            return True
        if stage == 'bronze_load' and cls.datasource is not None and cls.feed is not None:
            return True
        return getattr(cls, stage) is not getattr(FeedETL, stage)

    def count_records(self, raw_data) -> int | None:
        """
        Number of records in an extract payload, for the extract operation's
        record_count. The default counts list/tuple payloads; ETLs whose
        extract returns a document (e.g. market.csgo.com's index) override
        this with the meaningful count for their endpoint.
        """
        if isinstance(raw_data, (list, tuple)):
            return len(raw_data)
        return None

    def note_bad_rows(self, bad_rows: int, breakdown: dict[str, int] | None = None) -> None:
        """
        Records how many source rows the current stage could not read
        cleanly, as ``bad_rows=<n>`` plus a breakdown of the nonzero
        counts, e.g. ``bad_rows=3 (invalid=2, duplicate=1)``. Call it even
        when ``bad_rows`` is 0, so the operation row shows the check ran.
        """
        detail = ', '.join(f"{key}={count}" for key, count in sorted((breakdown or {}).items()) if count)
        self._stage_note = f"bad_rows={bad_rows}" + (f" ({detail})" if detail else '')

    def take_stage_note(self) -> str | None:
        """Returns the note the last stage recorded (None if it recorded
        none) and clears it, so a note never leaks into the next stage's
        operation."""
        note, self._stage_note = self._stage_note, None
        return note

    def log(self, message):
        """Logs an info line through the shared 'chalice' logger."""
        logger.info(message)
