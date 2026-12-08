from sqlalchemy import Column, String, DateTime, Integer, Index, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from chalicelib.db import Base

class EventLogDetails(Base):
    __tablename__ = 'event_log_details'

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(UUID(as_uuid=True), nullable=False)
    event_type = Column(String, nullable=True)
    source = Column(String, nullable=False)
    # Lifecycle status: 'Queued' | 'Running' | 'Completed' | 'Failed'.
    # Nullable for historical rows that predate the column.
    status = Column(String, nullable=True)
    # Datasource the event ran for, from the pipeline definition (Integer
    # ID; NULL for historical rows, including the retired cross-source
    # test_api_connectors check).
    datasource_id = Column(Integer, nullable=True)
    # Error (type + message, truncated to 2000 chars) when status 'Failed'.
    error_message = Column(Text, nullable=True)
    start_time = Column(DateTime, server_default=func.now())
    end_time = Column(DateTime, nullable=True)

    __table_args__ = (
        Index('idx_event_log_event_id', 'event_id'),
        {'schema': 'skinsense'}
    )
