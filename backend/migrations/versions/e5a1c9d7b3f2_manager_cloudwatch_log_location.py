"""manager_log_details: CloudWatch log group, stream and Lambda request ID

Lets the pipeline health page link each manager to the consumer Lambda
invocation's logs.

Revision ID: e5a1c9d7b3f2
Revises: d2b8f6a4c9e7
Create Date: 2026-12-08 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers for Alembic.
revision: str = 'e5a1c9d7b3f2'
down_revision: Union[str, Sequence[str], None] = 'd2b8f6a4c9e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = 'skinsense'
COLUMNS = ['log_group', 'log_stream', 'lambda_request_id']


def upgrade() -> None:
    """Upgrade schema."""
    for column in COLUMNS:
        op.add_column('manager_log_details', sa.Column(column, sa.String(), nullable=True), schema=SCHEMA)


def downgrade() -> None:
    """Downgrade schema."""
    for column in reversed(COLUMNS):
        op.drop_column('manager_log_details', column, schema=SCHEMA)
