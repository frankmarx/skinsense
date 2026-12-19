"""accounts schema and accounts.account

One row per Cognito user, in its own schema apart from the skin data.
Stripe tables will join it later (docs/flows/accounts.md).

Revision ID: a7c3e9f1b5d2
Revises: e5a1c9d7b3f2
Create Date: 2026-12-19 23:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers for Alembic.
revision: str = 'a7c3e9f1b5d2'
down_revision: Union[str, Sequence[str], None] = 'e5a1c9d7b3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = 'accounts'


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(f'CREATE SCHEMA IF NOT EXISTS {SCHEMA}')
    op.create_table(
        'account',
        sa.Column('account_id', postgresql.UUID(as_uuid=True), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('cognito_sub', sa.String(), nullable=False),
        sa.Column('email', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('account_id'),
        sa.UniqueConstraint('cognito_sub'),
        schema=SCHEMA,
    )
    op.create_index('idx_account_email', 'account', ['email'], unique=False, schema=SCHEMA)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('idx_account_email', table_name='account', schema=SCHEMA)
    op.drop_table('account', schema=SCHEMA)
    op.execute(f'DROP SCHEMA IF EXISTS {SCHEMA}')
