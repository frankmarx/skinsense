from sqlalchemy import Column, String, Float, Integer, Date, DateTime, ForeignKey, ForeignKeyConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from chalicelib.db import Base

class ItemDayListing(Base):
    """
    One item's listing summary on one datasource for one day (UTC date of
    the source snapshot). Prices are in dollars. Columns a source does not
    provide stay NULL:

    - CSFloat price list: listings_count, min_price.
    - Skinport /v1/items: every price column (Doppler-style phases are
      combined into one row per item; see chalicelib.etl.skinport.item_listings).
    - market.csgo.com /v2/prices/USD.json: listings_count, min_price.

    ``snapshot_ts`` is the time of the source snapshot that last changed
    the row's values (written on insert and on change, never compared), so
    a later snapshot with identical values leaves the row unchanged.
    """
    __tablename__ = 'item_day_listing'

    item_id = Column(UUID(as_uuid=True), primary_key=True)
    datasource_id = Column(String, primary_key=True)
    day = Column(Date, primary_key=True)
    
    listings_count = Column(Integer, default=0)
    min_price = Column(Float)
    max_price = Column(Float)
    mean_price = Column(Float)
    median_price = Column(Float)
    # The marketplace's own price estimate (Skinport suggested_price).
    suggested_price = Column(Float)
    snapshot_ts = Column(DateTime(timezone=True))
    ins_job_id = Column(UUID(as_uuid=True), nullable=False)
    upd_job_id = Column(UUID(as_uuid=True), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ['item_id'],
            ['skinsense.item_master.item_id'],
        ),
        ForeignKeyConstraint(
            ['datasource_id'],
            ['skinsense.datasource.datasource_id'],
        ),
        {'schema': 'skinsense'},
    )

    item = relationship("ItemMaster", back_populates="day_listings")
    datasource = relationship("Datasource", back_populates="day_listings")
