"""event -> manager -> job -> operation logs; silver lineage on op_id

Replaces the event/job log tables with four levels (see
docs/pipeline.md):

- event_log_details: one row per EventBridge trigger or manual run.
- manager_log_details: one row per manager run (one SQS message).
- job_log_details: one row per ETL run inside a manager (new meaning).
- operation_log_details: one row per ETL stage (what job_log_details
  used to hold).

The old log tables are dropped, not migrated: job_log_details changes
meaning and the project is not in production yet. Silver lineage columns
are renamed ins_job_id/upd_job_id -> ins_op_id/upd_op_id with their values
kept (they now point at purged rows; there is no FK).

Revision ID: d2b8f6a4c9e7
Revises: c7a2e5d8f1b3
Create Date: 2026-12-08 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers for Alembic.
revision: str = 'd2b8f6a4c9e7'
down_revision: Union[str, Sequence[str], None] = 'c7a2e5d8f1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = 'skinsense'
SILVER_TABLES = ['item_master', 'item_day_listing', 'item_day_sale', 'item_listing_detail']


def _drop_old_log_tables() -> None:
    op.drop_index('idx_job_log_job_id', table_name='job_log_details', schema=SCHEMA, if_exists=True)
    op.drop_index('idx_job_log_event_id', table_name='job_log_details', schema=SCHEMA, if_exists=True)
    op.drop_index('idx_event_log_event_id', table_name='event_log_details', schema=SCHEMA, if_exists=True)
    op.drop_table('job_log_details', schema=SCHEMA)
    op.drop_table('event_log_details', schema=SCHEMA)


def upgrade() -> None:
    """Upgrade schema."""
    _drop_old_log_tables()

    op.create_table(
        'event_log_details',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('schedule_name', sa.String(), nullable=True),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('start_time', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.Column('end_time', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('event_id'),
        schema=SCHEMA,
    )
    op.create_index('idx_event_log_start_time', 'event_log_details', ['start_time'], schema=SCHEMA)

    op.create_table(
        'manager_log_details',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('manager_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('manager_name', sa.String(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('start_time', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.Column('end_time', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['event_id'], [f'{SCHEMA}.event_log_details.event_id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('manager_id'),
        schema=SCHEMA,
    )
    op.create_index('idx_manager_log_event_id', 'manager_log_details', ['event_id'], schema=SCHEMA)

    op.create_table(
        'job_log_details',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('job_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('manager_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('job_name', sa.String(), nullable=False),
        sa.Column('datasource_id', sa.Integer(), nullable=True),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('params', postgresql.JSONB(), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('start_time', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.Column('end_time', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['manager_id'], [f'{SCHEMA}.manager_log_details.manager_id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('job_id'),
        schema=SCHEMA,
    )
    op.create_index('idx_job_log_manager_id', 'job_log_details', ['manager_id'], schema=SCHEMA)

    op.create_table(
        'operation_log_details',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('op_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('job_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('stage', sa.String(), nullable=False),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column('datasource_id', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('record_count', sa.Integer(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('start_time', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.Column('end_time', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['job_id'], [f'{SCHEMA}.job_log_details.job_id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('op_id'),
        schema=SCHEMA,
    )
    op.create_index('idx_operation_log_job_id', 'operation_log_details', ['job_id'], schema=SCHEMA)

    for table in SILVER_TABLES:
        op.alter_column(table, 'ins_job_id', new_column_name='ins_op_id', schema=SCHEMA)
        op.alter_column(table, 'upd_job_id', new_column_name='upd_op_id', schema=SCHEMA)


def downgrade() -> None:
    """Downgrade schema (log tables come back empty, in their previous shape)."""
    for table in SILVER_TABLES:
        op.alter_column(table, 'ins_op_id', new_column_name='ins_job_id', schema=SCHEMA)
        op.alter_column(table, 'upd_op_id', new_column_name='upd_job_id', schema=SCHEMA)

    op.drop_table('operation_log_details', schema=SCHEMA)
    op.drop_table('job_log_details', schema=SCHEMA)
    op.drop_table('manager_log_details', schema=SCHEMA)
    op.drop_table('event_log_details', schema=SCHEMA)

    op.create_table(
        'event_log_details',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('event_type', sa.String(), nullable=True),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=True),
        sa.Column('datasource_id', sa.Integer(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('start_time', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.Column('end_time', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        schema=SCHEMA,
    )
    op.create_index('idx_event_log_event_id', 'event_log_details', ['event_id'], schema=SCHEMA)
    op.create_table(
        'job_log_details',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('job_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('event_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column('stage', sa.String(), nullable=True),
        sa.Column('datasource_id', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('record_count', sa.Integer(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('start_time', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.Column('end_time', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        schema=SCHEMA,
    )
    op.create_index('idx_job_log_job_id', 'job_log_details', ['job_id'], schema=SCHEMA)
    op.create_index('idx_job_log_event_id', 'job_log_details', ['event_id'], schema=SCHEMA)
