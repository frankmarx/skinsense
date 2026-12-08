"""item_day_listing: add max/mean/median/suggested prices and snapshot_ts

Room for the listing summaries of all three datasources: Skinport's
/v1/items also reports max, mean and median listing prices and a suggested
price; CSFloat and market.csgo.com leave those NULL. snapshot_ts records
when the source snapshot that last changed the row was taken.

Revision ID: c7a2e5d8f1b3
Revises: b3d9e1f7a2c4
Create Date: 2026-12-08 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers for Alembic.
revision: str = 'c7a2e5d8f1b3'
down_revision: Union[str, Sequence[str], None] = 'b3d9e1f7a2c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_PRICE_COLUMNS = ['max_price', 'mean_price', 'median_price', 'suggested_price']


def upgrade() -> None:
    """Upgrade schema."""
    for column in NEW_PRICE_COLUMNS:
        op.add_column('item_day_listing', sa.Column(column, sa.Float(), nullable=True), schema='skinsense')
    op.add_column('item_day_listing', sa.Column('snapshot_ts', sa.DateTime(timezone=True), nullable=True), schema='skinsense')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('item_day_listing', 'snapshot_ts', schema='skinsense')
    for column in reversed(NEW_PRICE_COLUMNS):
        op.drop_column('item_day_listing', column, schema='skinsense')
