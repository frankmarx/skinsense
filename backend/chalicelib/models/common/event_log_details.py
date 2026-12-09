from sqlalchemy import Column, DateTime, Index, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from chalicelib.db import Base


class EventLogDetails(Base):
    """
    One row per event: an EventBridge schedule trigger, or one manual run
    from the admin panel. An event only records what fired; it has no
    status of its own. Its outcome is its managers' (``/logs`` derives an
    event status from them).
    """
    __tablename__ = 'event_log_details'

    id = Column(Integer, primary_key=True, autoincrement=True)
    # The EventBridge event ID for scheduled events (unique, so a duplicate
    # delivery of the same trigger is detected); generated for manual runs.
    event_id = Column(UUID(as_uuid=True), nullable=False, unique=True)
    # What fired: the SCHEDULES key ('once_daily') for a schedule; for a
    # manual run, what was run ('once_daily', 'load_skinport' or
    # 'manual_<job>').
    event_name = Column(String, nullable=False)
    # 'scheduled' | 'manual'.
    source = Column(String, nullable=False)
    event_time = Column(DateTime, nullable=False, server_default=func.now())

    __table_args__ = (
        Index('idx_event_log_event_time', 'event_time'),
        {'schema': 'skinsense'}
    )
