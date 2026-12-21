from sqlalchemy import Column, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from chalicelib.db import Base


class ParentItemPaint(Base):
    """
    One row per paint a skin (ParentItemMaster) comes in, keyed by
    (``parent_item_id``, ``paint_index``).

    ``paint_index`` is the game's ID for the finish (the paint kit): AK-47
    | Redline is 282. Most skins have exactly one row. Doppler-style
    finishes have one row per phase, each with its own paint_index and a
    ``phase`` name ("Phase 2", "Ruby", "Emerald", ...); ``phase`` is NULL
    otherwise. A vanilla knife has no finish and gets paint_index 0.

    A listing's (def_index, paint_index) maps to exactly one parent and
    phase. Rows are written by the skin catalog ETL
    (chalicelib.etl.csgo_api.parent_item_master) and deleted with their
    parent.
    """
    __tablename__ = 'parent_item_paint'
    __table_args__ = {'schema': 'skinsense'}

    parent_item_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            'skinsense.parent_item_master.parent_item_id',
            name='fk_parent_item_paint_parent_item_id',
            ondelete='CASCADE',
        ),
        primary_key=True,
    )
    paint_index = Column(Integer, primary_key=True)
    phase = Column(String)
    ins_op_id = Column(UUID(as_uuid=True), nullable=False)
    upd_op_id = Column(UUID(as_uuid=True), nullable=False)

    parent = relationship("ParentItemMaster", back_populates="paints")
