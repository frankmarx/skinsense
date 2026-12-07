"""item_id to uuid, track_listings and souvenir on item_master

Revision ID: 734916b30fa1
Revises: aeddc1970210
Create Date: 2026-12-02 08:31:56.557496

Hand-written (autogenerate cannot handle dropping/recreating the FKs and
primary keys around the USING cast, nor the partial index):

1. Convert item_master.item_id and every referencing item_id column
   (item_day_listing, item_day_sale, item_listing_detail) from VARCHAR to
   native UUID with USING item_id::uuid. Existing ids keep their values.
2. Add item_master.track_listings and item_master.souvenir (BOOLEAN NOT
   NULL DEFAULT false).
3. Add a partial index on item_master(item_id) WHERE track_listings.

Constraint names match the live schema exactly (queried from
information_schema before writing this): item_master_pkey,
item_day_listing_pkey, item_day_sale_pkey, and the <table>_item_id_fkey
foreign keys. The datasource FKs never touch item_id and are left alone.

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '734916b30fa1'
down_revision: Union[str, Sequence[str], None] = 'aeddc1970210'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = 'skinsense'

# item_id columns to cast, keyed by table.
ITEM_ID_TABLES = ('item_master', 'item_day_listing', 'item_day_sale', 'item_listing_detail')


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Drop the FKs to item_master.item_id (they block both the PK drop
    #    and the type change on the referenced column).
    for table in ('item_day_listing', 'item_day_sale', 'item_listing_detail'):
        op.drop_constraint(f'{table}_item_id_fkey', table, type_='foreignkey', schema=SCHEMA)

    # 2. Drop the primary keys that include item_id (item_master's single
    #    PK; the day tables' composite PKs). item_listing_detail's PK
    #    (listing_id, datasource_id) does not include item_id and stays.
    op.drop_constraint('item_master_pkey', 'item_master', type_='primary', schema=SCHEMA)
    op.drop_constraint('item_day_listing_pkey', 'item_day_listing', type_='primary', schema=SCHEMA)
    op.drop_constraint('item_day_sale_pkey', 'item_day_sale', type_='primary', schema=SCHEMA)

    # 3. Cast every item_id column to native UUID; values are preserved.
    for table in ITEM_ID_TABLES:
        op.alter_column(
            table, 'item_id',
            type_=sa.UUID(as_uuid=True),
            postgresql_using='item_id::uuid',
            schema=SCHEMA,
        )

    # 4. Recreate the primary keys.
    op.create_primary_key('item_master_pkey', 'item_master', ['item_id'], schema=SCHEMA)
    op.create_primary_key('item_day_listing_pkey', 'item_day_listing',
                          ['item_id', 'datasource_id', 'day'], schema=SCHEMA)
    op.create_primary_key('item_day_sale_pkey', 'item_day_sale',
                          ['item_id', 'datasource_id', 'day'], schema=SCHEMA)

    # 5. Recreate the FKs to item_master.item_id with their original names.
    for table in ('item_day_listing', 'item_day_sale', 'item_listing_detail'):
        op.create_foreign_key(
            f'{table}_item_id_fkey',
            table, 'item_master',
            ['item_id'], ['item_id'],
            source_schema=SCHEMA, referent_schema=SCHEMA,
        )

    # 6. New columns and the partial index.
    op.add_column('item_master', sa.Column('track_listings', sa.Boolean(),
                  nullable=False, server_default=sa.text('false')), schema=SCHEMA)
    op.add_column('item_master', sa.Column('souvenir', sa.Boolean(),
                  nullable=False, server_default=sa.text('false')), schema=SCHEMA)
    op.create_index(
        'idx_item_master_track_listings', 'item_master', ['item_id'],
        unique=False, schema=SCHEMA,
        postgresql_where=sa.text('track_listings'),
    )


def downgrade() -> None:
    """Downgrade schema (restores VARCHAR item_id columns; the
    track_listings/souvenir data is dropped)."""
    # Reverse steps 6, 5, 2, 3 in order.
    op.drop_index('idx_item_master_track_listings', table_name='item_master', schema=SCHEMA)
    op.drop_column('item_master', 'souvenir', schema=SCHEMA)
    op.drop_column('item_master', 'track_listings', schema=SCHEMA)

    for table in ('item_day_listing', 'item_day_sale', 'item_listing_detail'):
        op.drop_constraint(f'{table}_item_id_fkey', table, type_='foreignkey', schema=SCHEMA)

    op.drop_constraint('item_master_pkey', 'item_master', type_='primary', schema=SCHEMA)
    op.drop_constraint('item_day_listing_pkey', 'item_day_listing', type_='primary', schema=SCHEMA)
    op.drop_constraint('item_day_sale_pkey', 'item_day_sale', type_='primary', schema=SCHEMA)

    for table in ITEM_ID_TABLES:
        op.alter_column(
            table, 'item_id',
            type_=sa.String(),
            postgresql_using='item_id::text',
            schema=SCHEMA,
        )

    op.create_primary_key('item_master_pkey', 'item_master', ['item_id'], schema=SCHEMA)
    op.create_primary_key('item_day_listing_pkey', 'item_day_listing',
                          ['item_id', 'datasource_id', 'day'], schema=SCHEMA)
    op.create_primary_key('item_day_sale_pkey', 'item_day_sale',
                          ['item_id', 'datasource_id', 'day'], schema=SCHEMA)

    for table in ('item_day_listing', 'item_day_sale', 'item_listing_detail'):
        op.create_foreign_key(
            f'{table}_item_id_fkey',
            table, 'item_master',
            ['item_id'], ['item_id'],
            source_schema=SCHEMA, referent_schema=SCHEMA,
        )
