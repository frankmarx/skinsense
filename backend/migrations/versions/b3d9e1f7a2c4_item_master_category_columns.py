"""item_master: item_type becomes the category; add base_item and finish

Until now item_type held the weapon/base name parsed from the
market_hash_name ("AK-47", "Karambit", "Sticker", "Clutch Case"). It now
holds the item's category in market.csgo.com's vocabulary ("Rifle",
"Knife", "Sticker", "Container", ...), filled by the item master ETLs.

- Adds base_item and copies the old item_type values into it, so the
  parsed weapon/base name is kept.
- Adds finish (the skin/paint name, "Redline"); the item master ETLs fill
  it on their next run.
- Clears item_type, so no row keeps a weapon name where a category is
  expected. The item master ETLs refill it.
- Adds a (non-unique) index on full_name: ETLs look items up by name.

Downgrade copies base_item back into item_type and drops the new columns
and index; categories are lost.

Revision ID: b3d9e1f7a2c4
Revises: a1f6d3c8e4b2
Create Date: 2026-12-08 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers for Alembic.
revision: str = 'b3d9e1f7a2c4'
down_revision: Union[str, Sequence[str], None] = 'a1f6d3c8e4b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('item_master', sa.Column('base_item', sa.String(), nullable=True), schema='skinsense')
    op.add_column('item_master', sa.Column('finish', sa.String(), nullable=True), schema='skinsense')
    op.execute("UPDATE skinsense.item_master SET base_item = item_type, item_type = NULL")
    op.create_index('idx_item_master_full_name', 'item_master', ['full_name'], unique=False, schema='skinsense')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('idx_item_master_full_name', table_name='item_master', schema='skinsense')
    op.execute("UPDATE skinsense.item_master SET item_type = base_item")
    op.drop_column('item_master', 'finish', schema='skinsense')
    op.drop_column('item_master', 'base_item', schema='skinsense')
