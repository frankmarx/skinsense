"""add job stage/datasource/record_count/error and event status/datasource/error

Job stages (extract, bronze_load, silver_transform, check), per-job record
counts, and event lifecycle statuses (Queued/Running/Completed/Failed) for
the pipeline registry rework; see docs/pipeline.md. All new columns are
nullable so historical rows keep their NULL (unknown) values.

Revision ID: c4e7f2a9b6d1
Revises: 734916b30fa1
Create Date: 2026-12-07 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers for Alembic.
revision: str = 'c4e7f2a9b6d1'
down_revision: Union[str, Sequence[str], None] = '734916b30fa1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('job_log_details', sa.Column('stage', sa.String(), nullable=True), schema='skinsense')
    op.add_column('job_log_details', sa.Column('datasource_id', sa.Integer(), nullable=True), schema='skinsense')
    op.add_column('job_log_details', sa.Column('record_count', sa.Integer(), nullable=True), schema='skinsense')
    op.add_column('job_log_details', sa.Column('error_message', sa.Text(), nullable=True), schema='skinsense')
    op.add_column('event_log_details', sa.Column('status', sa.String(), nullable=True), schema='skinsense')
    op.add_column('event_log_details', sa.Column('datasource_id', sa.Integer(), nullable=True), schema='skinsense')
    op.add_column('event_log_details', sa.Column('error_message', sa.Text(), nullable=True), schema='skinsense')


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('event_log_details', 'error_message', schema='skinsense')
    op.drop_column('event_log_details', 'datasource_id', schema='skinsense')
    op.drop_column('event_log_details', 'status', schema='skinsense')
    op.drop_column('job_log_details', 'error_message', schema='skinsense')
    op.drop_column('job_log_details', 'record_count', schema='skinsense')
    op.drop_column('job_log_details', 'datasource_id', schema='skinsense')
    op.drop_column('job_log_details', 'stage', schema='skinsense')
