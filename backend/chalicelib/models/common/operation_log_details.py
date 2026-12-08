from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from chalicelib.db import Base


class OperationLogDetails(Base):
    """
    One row per operation: one stage of a job ('extract', 'bronze_load',
    'silver_transform'). The bronze_load operation's ``op_id`` keys its
    bronze objects and is the lineage stamped on silver rows
    (``ins_op_id``/``upd_op_id``).
    """
    __tablename__ = 'operation_log_details'

    id = Column(Integer, primary_key=True, autoincrement=True)
    op_id = Column(UUID(as_uuid=True), nullable=False, unique=True)
    job_id = Column(
        UUID(as_uuid=True), ForeignKey('skinsense.job_log_details.job_id'), nullable=False
    )
    # 'extract' | 'bronze_load' | 'silver_transform'.
    stage = Column(String, nullable=False)
    # Free-text description of the work (e.g. 'Loading raw records to bronze').
    action = Column(String, nullable=False)
    # Datasource the operation ran for, inherited from its job.
    datasource_id = Column(Integer, nullable=True)
    # 'Running' | 'Completed' | 'Failed'.
    status = Column(String, nullable=False)
    # Records processed: extracted, written to bronze, or silver rows
    # inserted or updated, depending on the stage.
    record_count = Column(Integer, nullable=True)
    # Exception type + message (truncated to 2000 chars) when the operation
    # failed. A successful operation may carry a note instead, e.g.
    # 'bad_rows=0' from stages that count source rows they could not read.
    error_message = Column(Text, nullable=True)
    start_time = Column(DateTime, server_default=func.now())
    end_time = Column(DateTime, nullable=True)

    __table_args__ = (
        Index('idx_operation_log_job_id', 'job_id'),
        {'schema': 'skinsense'}
    )
