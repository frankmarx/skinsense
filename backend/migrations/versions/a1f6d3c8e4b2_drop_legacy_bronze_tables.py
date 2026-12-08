"""drop legacy bronze tables

Bronze data now lives in S3 (see chalicelib/storage/bronze_s3.py), so the
Postgres bronze tables are no longer written to or read from. Drops
csfloat_listing, csfloat_listing_detail, skinport_item and
skinport_sales_history. Downgrade recreates the empty tables; their data
is not restored.

Revision ID: a1f6d3c8e4b2
Revises: c4e7f2a9b6d1
Create Date: 2026-12-07 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers for Alembic.
revision: str = 'a1f6d3c8e4b2'
down_revision: Union[str, Sequence[str], None] = 'c4e7f2a9b6d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_index('idx_skinport_sales_history_job_id', table_name='skinport_sales_history', schema='skinsense')
    op.drop_table('skinport_sales_history', schema='skinsense')
    op.drop_index('idx_skinport_item_job_id', table_name='skinport_item', schema='skinsense')
    op.drop_table('skinport_item', schema='skinsense')
    op.drop_table('csfloat_listing_detail', schema='skinsense')
    op.drop_table('csfloat_listing', schema='skinsense')


def downgrade() -> None:
    """Downgrade schema."""
    op.create_table('csfloat_listing',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('job_id', sa.String(), nullable=True),
    sa.Column('market_hash_name', sa.String(), nullable=True),
    sa.Column('quantity', sa.Integer(), nullable=True),
    sa.Column('min_price', sa.Integer(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    schema='skinsense'
    )
    op.create_table('csfloat_listing_detail',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('job_id', sa.String(), nullable=True),
    sa.Column('listing_id', sa.String(), nullable=True),
    sa.Column('created_at', sa.String(), nullable=True),
    sa.Column('type', sa.String(), nullable=True),
    sa.Column('price', sa.Integer(), nullable=True),
    sa.Column('state', sa.String(), nullable=True),
    sa.Column('is_seller', sa.Boolean(), nullable=True),
    sa.Column('is_watchlisted', sa.Boolean(), nullable=True),
    sa.Column('watchers', sa.Integer(), nullable=True),
    sa.Column('seller', sa.JSON(), nullable=True),
    sa.Column('item', sa.JSON(), nullable=True),
    sa.Column('reference', sa.JSON(), nullable=True),
    sa.Column('auction_details', sa.JSON(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    schema='skinsense'
    )
    op.create_table('skinport_item',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('job_id', sa.String(), nullable=False),
    sa.Column('market_hash_name', sa.String(), nullable=False),
    sa.Column('currency', sa.String(), nullable=False),
    sa.Column('suggested_price', sa.Float(), nullable=True),
    sa.Column('item_page', sa.String(), nullable=True),
    sa.Column('market_page', sa.String(), nullable=True),
    sa.Column('min_price', sa.Float(), nullable=True),
    sa.Column('max_price', sa.Float(), nullable=True),
    sa.Column('mean_price', sa.Float(), nullable=True),
    sa.Column('median_price', sa.Float(), nullable=True),
    sa.Column('quantity', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.BigInteger(), nullable=True),
    sa.Column('updated_at', sa.BigInteger(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    schema='skinsense'
    )
    op.create_index('idx_skinport_item_job_id', 'skinport_item', ['job_id'], unique=False, schema='skinsense')
    op.create_table('skinport_sales_history',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('job_id', sa.String(), nullable=False),
    sa.Column('market_hash_name', sa.String(), nullable=False),
    sa.Column('version', sa.String(), nullable=True),
    sa.Column('currency', sa.String(), nullable=False),
    sa.Column('item_page', sa.String(), nullable=True),
    sa.Column('market_page', sa.String(), nullable=True),
    sa.Column('last_24_hours_min', sa.Float(), nullable=True),
    sa.Column('last_24_hours_max', sa.Float(), nullable=True),
    sa.Column('last_24_hours_avg', sa.Float(), nullable=True),
    sa.Column('last_24_hours_median', sa.Float(), nullable=True),
    sa.Column('last_24_hours_volume', sa.Integer(), nullable=True),
    sa.Column('last_7_days_min', sa.Float(), nullable=True),
    sa.Column('last_7_days_max', sa.Float(), nullable=True),
    sa.Column('last_7_days_avg', sa.Float(), nullable=True),
    sa.Column('last_7_days_median', sa.Float(), nullable=True),
    sa.Column('last_7_days_volume', sa.Integer(), nullable=True),
    sa.Column('last_30_days_min', sa.Float(), nullable=True),
    sa.Column('last_30_days_max', sa.Float(), nullable=True),
    sa.Column('last_30_days_avg', sa.Float(), nullable=True),
    sa.Column('last_30_days_median', sa.Float(), nullable=True),
    sa.Column('last_30_days_volume', sa.Integer(), nullable=True),
    sa.Column('last_90_days_min', sa.Float(), nullable=True),
    sa.Column('last_90_days_max', sa.Float(), nullable=True),
    sa.Column('last_90_days_avg', sa.Float(), nullable=True),
    sa.Column('last_90_days_median', sa.Float(), nullable=True),
    sa.Column('last_90_days_volume', sa.Integer(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    schema='skinsense'
    )
    op.create_index('idx_skinport_sales_history_job_id', 'skinport_sales_history', ['job_id'], unique=False, schema='skinsense')
