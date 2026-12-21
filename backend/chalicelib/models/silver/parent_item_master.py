from sqlalchemy import Column, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from chalicelib.db import Base


class ParentItemMaster(Base):
    """
    One row per skin: a weapon or knife/glove and its finish, across every
    wear, StatTrak™ and Souvenir variant. "P250 | Asiimov" is one parent
    for its nine item_master rows; a vanilla knife ("★ Karambit") has
    finish "Default".

    Keyed by ``parent_item_id``; (``base_item``, ``finish``) is unique and
    is how item_master rows find their parent. Only items with a real wear
    or a leading "★" get a parent (stickers, cases and the like do not).
    Rows are created and linked by
    chalicelib.etl.shared.item_master.link_parent_items.
    """
    __tablename__ = 'parent_item_master'
    __table_args__ = (
        UniqueConstraint('base_item', 'finish', name='uq_parent_item_master_base_item_finish'),
        {'schema': 'skinsense'},
    )

    parent_item_id = Column(UUID(as_uuid=True), primary_key=True)
    # Display name: "P250 | Asiimov", or "Karambit" for a vanilla knife.
    name = Column(String, nullable=False)
    base_item = Column(String, nullable=False)
    finish = Column(String, nullable=False)
    ins_op_id = Column(UUID(as_uuid=True), nullable=False)
    upd_op_id = Column(UUID(as_uuid=True), nullable=False)

    items = relationship("ItemMaster", back_populates="parent")
