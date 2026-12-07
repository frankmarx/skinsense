from sqlalchemy import Boolean, Column, Index, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from chalicelib.db import Base

class ItemMaster(Base):
    __tablename__ = 'item_master'
    __table_args__ = (
        # Partial index over the items we pull individual listings for.
        Index(
            'idx_item_master_track_listings',
            'item_id',
            postgresql_where=text('track_listings'),
        ),
        {'schema': 'skinsense'},
    )

    item_id = Column(UUID(as_uuid=True), primary_key=True)

    full_name = Column(String, nullable=False)
    item_type = Column(String)
    wear = Column(String)
    stat_track = Column(Boolean)
    # True means we pull individual listings for this item.
    track_listings = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    souvenir = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    ins_job_id = Column(UUID(as_uuid=True), nullable=False)
    upd_job_id = Column(UUID(as_uuid=True), nullable=False)

    # Relationships
    day_sales = relationship("ItemDaySales", back_populates="item")
    day_listings = relationship("ItemDayListing", back_populates="item")
    listing_details = relationship("ItemListingDetail", back_populates="item")
