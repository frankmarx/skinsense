from sqlalchemy import Column, DateTime, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from chalicelib.db import Base


class EventLogDetails(Base):
    """
    One row per event: an EventBridge schedule trigger, or one manual run
    from the admin panel. An event dispatches one or more managers.
    """
    __tablename__ = 'event_log_details'

    id = Column(Integer, primary_key=True, autoincrement=True)
    # The EventBridge event ID for scheduled events (unique, so a duplicate
    # delivery of the same trigger is detected); generated for manual runs.
    event_id = Column(UUID(as_uuid=True), nullable=False, unique=True)
    # SCHEDULES key that fired the event; NULL for manual runs.
    schedule_name = Column(String, nullable=True)
    # 'scheduled' | 'manual'.
    source = Column(String, nullable=False)
    # 'Queued' | 'Running' | 'Completed' | 'Failed'.
    status = Column(String, nullable=False)
    # Why the event failed (e.g. which managers failed), truncated to 2000 chars.
    error_message = Column(Text, nullable=True)
    start_time = Column(DateTime, server_default=func.now())
    end_time = Column(DateTime, nullable=True)

    __table_args__ = (
        Index('idx_event_log_start_time', 'start_time'),
        {'schema': 'skinsense'}
    )
