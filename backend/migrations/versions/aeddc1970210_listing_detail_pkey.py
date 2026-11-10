"""listing detail pkey

Revision ID: aeddc1970210
Revises: f4c45a6d9cb6
Create Date: 2026-10-29 13:01:45.202741

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'aeddc1970210'
down_revision: Union[str, Sequence[str], None] = 'f4c45a6d9cb6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Replace the single-column primary key (listing_id) with the composite
    # (datasource_id, listing_id) so each marketplace's listings are keyed
    # independently. Autogenerate cannot detect PK changes; hand-written.
    op.drop_constraint(
        'item_listing_detail_pkey',
        'item_listing_detail',
        type_='primary',
        schema='skinsense',
    )
    op.create_primary_key(
        'item_listing_detail_pkey',
        'item_listing_detail',
        ['datasource_id', 'listing_id'],
        schema='skinsense',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        'item_listing_detail_pkey',
        'item_listing_detail',
        type_='primary',
        schema='skinsense',
    )
    op.create_primary_key(
        'item_listing_detail_pkey',
        'item_listing_detail',
        ['listing_id'],
        schema='skinsense',
    )
