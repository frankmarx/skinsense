from sqlalchemy import Column, Integer, Float, Date, DateTime, String, ForeignKeyConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from chalicelib.db import Base


class ItemPaintDayListing(Base):
    """
    One item's listing summary for one paint (a Doppler-style phase) on
    one datasource for one day (UTC date of the source snapshot). The
    per-phase detail behind ItemDayListing, same columns and units
    (dollars; NULL where the source lacks a column).

    Only sources that split listings by phase write here (Skinport
    /v1/items reports Doppler and Gamma Doppler once per phase). Items
    without phases get no rows.

    ``paint_index`` is the phase's paint in ``parent_item_paint``. There is
    no foreign key to it: that table is keyed by (parent_item_id,
    paint_index), so the link is a join through
    ``item_master.parent_item_id``, resolved by the ETL (parent + phase
    name) before writing.

    ``snapshot_ts`` is the time of the source snapshot that last changed
    the row's values, as in ItemDayListing.
    """
    __tablename__ = 'item_paint_day_listing'

    item_id = Column(UUID(as_uuid=True), primary_key=True)
    paint_index = Column(Integer, primary_key=True)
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
    ins_op_id = Column(UUID(as_uuid=True), nullable=False)
    upd_op_id = Column(UUID(as_uuid=True), nullable=False)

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

    item = relationship("ItemMaster", back_populates="paint_day_listings")
    datasource = relationship("Datasource", back_populates="paint_day_listings")
