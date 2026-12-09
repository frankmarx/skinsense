from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from chalicelib.db import Base

class JobLogDetails(Base):
    """
    One row per job: one ETL run inside a manager, in the manager's order.
    A job's stages are logged as operations. Params and datasource live
    here only: every operation of a job shares them.
    """
    __tablename__ = 'job_log_details'

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(UUID(as_uuid=True), nullable=False, unique=True)
    manager_id = Column(
        UUID(as_uuid=True), ForeignKey('skinsense.manager_log_details.manager_id'), nullable=False
    )
    # JOB_DEFINITIONS key, e.g. 'skinport_item_master'.
    job_name = Column(String, nullable=False)
    # Datasource the job ran for (Integer ID); NULL for a job that isn't
    # tied to one datasource.
    datasource_id = Column(Integer, nullable=True)
    # Position in the manager's job list (0-based).
    position = Column(Integer, nullable=False)
    # Params the job ran with (manual runs only; {} on a schedule).
    params = Column(JSONB, nullable=True)
    # 'Running' | 'Completed' | 'Failed' | 'Skipped' (an earlier job in the
    # manager failed, so this one never ran).
    status = Column(String, nullable=False)
    error_message = Column(Text, nullable=True)
    start_time = Column(DateTime, server_default=func.now())
    end_time = Column(DateTime, nullable=True)

    __table_args__ = (
        Index('idx_job_log_manager_id', 'manager_id'),
        {'schema': 'skinsense'}
    )
