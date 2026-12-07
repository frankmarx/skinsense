from abc import ABC, abstractmethod


class FeedLoader(ABC):
    """
    Base class for every feed pipeline's extract -> bronze -> silver stages.

    Contract (enforced by the generic runner in
    ``chalicelib.orchestration.pipeline_registry.run_feed_event``):

    - ``extract(**params)`` returns the raw records exactly as the API
      returned them (list of dicts, or the endpoint's raw index document).
      Only the params the stage needs are declared by each loader.
    - ``bronze_load(raw_data, job_id)`` writes the raw records to bronze
      (S3 object or bronze table) keyed by the job's
      ``job_log_details.job_id`` and returns the number of records written
      (``int``), used as the job's ``record_count``.
    - ``silver_transform(job_id, **params)`` reads its input back from
      bronze **by the bronze_load job's ID** — never from the in-memory
      extract payload — and returns the number of silver rows inserted or
      updated (``int``). Lineage columns (``ins_job_id``/``upd_job_id``) are
      stamped with that same job ID.
    """

    def __init__(self, datasource_id: str):
        self.datasource_id = datasource_id

    @abstractmethod
    def extract(self, **params):
        """Fetches the raw records. Returns them verbatim (see class docstring)."""
        pass

    @abstractmethod
    def bronze_load(self, raw_data, job_id: str) -> int:
        """Writes raw records to bronze, keyed by job_id. Returns the count written."""
        pass

    @abstractmethod
    def silver_transform(self, job_id: str, **params) -> int:
        """Reads bronze by job_id and upserts silver. Returns rows inserted or updated."""
        pass

    def count_records(self, raw_data) -> int | None:
        """
        Number of records in an extract payload, for the extract job's
        record_count. The default counts list/tuple payloads; loaders whose
        extract returns a document (e.g. market.csgo.com's index) override
        this with the meaningful count for their endpoint.
        """
        if isinstance(raw_data, (list, tuple)):
            return len(raw_data)
        return None

    def log(self, message):
        # We can route this to the logger if needed, or app log
        print(message)
