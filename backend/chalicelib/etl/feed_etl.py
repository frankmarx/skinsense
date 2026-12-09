from abc import ABC, abstractmethod


class FeedETL(ABC):
    """
    Base class for every ETL: defines its extract, load and transform
    stages. A job (``chalicelib.orchestration.definitions.JobDefinition``)
    runs one ETL; each stage it runs is logged as an operation.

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
      (``int``), used as the operation's ``record_count``.
    - ``silver_transform(op_id, **params)`` reads its input back from
      bronze **by the bronze_load operation's ID** — never from the in-memory
      extract payload — and returns the number of silver rows inserted or
      updated (``int``). Lineage columns (``ins_op_id``/``upd_op_id``) are
      stamped with that same operation ID.

    ``bronze_load`` and ``silver_transform`` are optional: override the ones
    the job's stages run. The definitions are checked at import time: every
    stage a job lists must be implemented by its ETL class.

    A stage that can meet bad source rows reports how many with
    ``note_bad_rows``; the runner stores that note in the operation's
    ``error_message`` even when the operation succeeds (see ``take_stage_note``).
    """

    def __init__(self, datasource_id: str):
        self.datasource_id = datasource_id
        self._stage_note: str | None = None

    @abstractmethod
    def extract(self, **params):
        """Fetches the raw records. Returns them verbatim (see class docstring)."""
        pass

    def bronze_load(self, raw_data, op_id: str) -> int:
        """Writes raw records to bronze, keyed by op_id. Returns the count written."""
        raise NotImplementedError(f"{type(self).__name__} does not implement bronze_load")

    def silver_transform(self, op_id: str, **params) -> int:
        """Reads bronze by op_id and upserts silver. Returns rows inserted or updated."""
        raise NotImplementedError(f"{type(self).__name__} does not implement silver_transform")

    @classmethod
    def implements(cls, stage: str) -> bool:
        """True when this class overrides the given stage method."""
        if stage == 'extract':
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
        # We can route this to the logger if needed, or app log
        print(message)
