from sqlalchemy import Column, String, DateTime, Integer, Index, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from chalicelib.db import Base

class JobLogDetails(Base):
    __tablename__ = 'job_log_details'

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(UUID(as_uuid=True), nullable=False)
    event_id = Column(UUID(as_uuid=True), nullable=False)
    action = Column(String, nullable=False)
    # Structured stage of the job: 'extract' | 'bronze_load' |
    # 'silver_transform' ('check' on historical rows from the retired
    # test_api_connectors check). Nullable for rows that predate the column.
    stage = Column(String, nullable=True)
    # Datasource the job ran for, inherited from the event's pipeline
    # (Integer ID; NULL for cross-source pipelines and historical rows).
    datasource_id = Column(Integer, nullable=True)
    status = Column(String, nullable=False)
    # Records processed by the job: extracted, written to bronze, or silver
    # rows inserted or updated, depending on the stage.
    record_count = Column(Integer, nullable=True)
    # Exception type + message (truncated to 2000 chars) when the job failed.
    # A successful job may carry a note instead, e.g. 'bad_rows=0' from
    # stages that count source rows they could not read cleanly.
    error_message = Column(Text, nullable=True)
    start_time = Column(DateTime, server_default=func.now())
    end_time = Column(DateTime, nullable=True)

    __table_args__ = (
        Index('idx_job_log_job_id', 'job_id'),
        Index('idx_job_log_event_id', 'event_id'),
        {'schema': 'skinsense'}
    )
