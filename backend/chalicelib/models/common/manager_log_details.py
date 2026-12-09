from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from chalicelib.db import Base


class ManagerLogDetails(Base):
    """
    One row per manager run: one SQS message, one consumer Lambda
    invocation. A manager runs its jobs in order.
    """
    __tablename__ = 'manager_log_details'

    id = Column(Integer, primary_key=True, autoincrement=True)
    manager_id = Column(UUID(as_uuid=True), nullable=False, unique=True)
    event_id = Column(
        UUID(as_uuid=True), ForeignKey('skinsense.event_log_details.event_id'), nullable=False
    )
    # MANAGERS key, or 'manual_<job>' for a single job run from the admin panel.
    manager_name = Column(String, nullable=False)
    # Order the event dispatched it in (0-based). Managers of one event run
    # one at a time, but not necessarily in this order.
    position = Column(Integer, nullable=False)
    # 'Queued' | 'Running' | 'Completed' | 'Failed'.
    status = Column(String, nullable=False)
    error_message = Column(Text, nullable=True)
    start_time = Column(DateTime, server_default=func.now())
    end_time = Column(DateTime, nullable=True)
    # Where the consumer Lambda invocation that ran this manager logged,
    # set when it claims the manager (null for managers that never ran).
    # Used to link the health page to the CloudWatch logs.
    log_group = Column(String, nullable=True)
    log_stream = Column(String, nullable=True)
    lambda_request_id = Column(String, nullable=True)

    __table_args__ = (
        Index('idx_manager_log_event_id', 'event_id'),
        {'schema': 'skinsense'}
    )
