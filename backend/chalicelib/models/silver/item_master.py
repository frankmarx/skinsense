from sqlalchemy import Boolean, Column, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from chalicelib.db import Base

class ItemMaster(Base):
    """
    One row per item, keyed by ``item_id`` only.

    ``full_name`` is the item's market_hash_name, exactly as the
    marketplaces send it (no case or whitespace normalization: Steam has
    distinct items that differ only by case, e.g. "Sticker | NiKo | Paris
    2023" and "Sticker | niko  | Paris 2023"). ETLs look items up by
    full_name to find the item_id, so a renamed item gets a new row. The
    name is deliberately not unique; ETLs serialize their inserts with an
    advisory lock instead (see chalicelib.etl.shared.item_master).

    ``item_type`` is the item's category in market.csgo.com's vocabulary
    ("Rifle", "Sniper Rifle", "Knife", "Gloves", "Sticker", "Container",
    "Charm", ...; see chalicelib.etl.shared.item_type). It is filled by the
    item master ETLs; market.csgo.com is the preferred source and updates
    it, while Skinport only sets it on rows it inserts.

    ``base_item`` and ``finish`` are parsed from the name (see
    chalicelib.etl.shared.market_hash_name): "StatTrak™ AK-47 | Redline
    (Field-Tested)" -> base_item "AK-47", finish "Redline".

    ``parent_item_id`` groups an item's wear, StatTrak™ and Souvenir
    variants under one skin (see ParentItemMaster). NULL for items with no
    real wear and no leading "★" (stickers, cases, ...).
    """
    __tablename__ = 'item_master'
    __table_args__ = (
        # Partial index over the items we pull individual listings for.
        Index(
            'idx_item_master_track_listings',
            'item_id',
            postgresql_where=text('track_listings'),
        ),
        # ETLs resolve item_ids by name.
        Index('idx_item_master_full_name', 'full_name'),
        Index('idx_item_master_parent_item_id', 'parent_item_id'),
        {'schema': 'skinsense'},
    )

    item_id = Column(UUID(as_uuid=True), primary_key=True)

    full_name = Column(String, nullable=False)
    item_type = Column(String)
    base_item = Column(String)
    finish = Column(String)
    wear = Column(String)
    stat_track = Column(Boolean)
    # True means we pull individual listings for this item.
    track_listings = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    souvenir = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    parent_item_id = Column(
        UUID(as_uuid=True),
        ForeignKey('skinsense.parent_item_master.parent_item_id', name='fk_item_master_parent_item_id'),
        nullable=True,
    )
    ins_op_id = Column(UUID(as_uuid=True), nullable=False)
    upd_op_id = Column(UUID(as_uuid=True), nullable=False)

    # Relationships
    parent = relationship("ParentItemMaster", back_populates="items")
    day_sales = relationship("ItemDaySales", back_populates="item")
    day_listings = relationship("ItemDayListing", back_populates="item")
    paint_day_listings = relationship("ItemPaintDayListing", back_populates="item")
    listing_details = relationship("ItemListingDetail", back_populates="item")
