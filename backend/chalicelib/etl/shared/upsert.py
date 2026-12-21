"""
Shared silver upsert helper for ETLs.

Implements the operation-lineage upsert contract used by all silver writes:

- Insert: data columns plus ins_op_id and upd_op_id set to the loading
  operation's ID.
- Conflict, values changed: data columns and upd_op_id refreshed;
  ins_op_id never modified.
- Conflict, values unchanged: the row (including upd_op_id) is left
  exactly as it was.

Change detection and the write happen in one PostgreSQL statement per
batch: ``INSERT ... ON CONFLICT (<conflict_columns>) DO UPDATE SET ... WHERE
(<existing data columns>) IS DISTINCT FROM (<excluded data columns>)``,
which compares NULLs correctly (NULL vs NULL is unchanged, NULL vs value
is changed) and avoids a read per row.
"""
import logging
from contextlib import nullcontext

from sqlalchemy import literal_column, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert

from chalicelib.utils.log_context import log_step

logger = logging.getLogger('chalice')

# Default rows per upsert statement; keeps statement size and Neon round
# trips low.
DEFAULT_BATCH_SIZE = 500


def conditional_upsert(db, model, values: list[dict], conflict_columns: list[str],
                       data_columns: list[str], batch_size: int = DEFAULT_BATCH_SIZE,
                       refresh_columns: list[str] | None = None, step: str | None = None) -> dict:
    """
    Batched conditional upsert with operation-lineage semantics.

    ``values`` rows must contain: the conflict columns, the data columns,
    and the lineage columns ``ins_op_id``/``upd_op_id`` (both set to the
    loading operation's ID; upd_op_id is refreshed only when a row changes).
    Any other columns (e.g. a natural-key ``day``) are written on insert
    only and never compared.

    Args:
        db: SQLAlchemy session (inside the ETL's transaction).
        model: SQLAlchemy model class of the silver table.
        values (list[dict]): Rows to upsert, keyed by column name.
        conflict_columns (list[str]): Conflict target columns; must match a
            primary key or unique constraint.
        data_columns (list[str]): Marketplace data columns compared and
            updated on conflict. Exclude lineage columns, the primary/
            conflict key, and auto-changing audit columns.
        batch_size (int): Rows per statement.
        refresh_columns (list[str] | None): Columns written along with the
            data columns when a row changes, but never compared (e.g. a
            snapshot timestamp that differs on every run). An otherwise
            unchanged row keeps its stored value.
        step (str | None): When given, the upsert is logged as this step
            (chalicelib.utils.log_context.log_step) with its row counts.

    Returns:
        dict: Counts with keys 'inserted', 'updated', 'unchanged'.
        Inserted vs updated is counted per batch via ``RETURNING xmax``
        (inserted rows have xmax = 0 within the transaction; the driver
        returns xid as a string, hence the int() cast). Unchanged rows are
        excluded by the WHERE clause and derived as batch size minus rows
        returned.
    """
    table = model.__table__
    with log_step(step) if step else nullcontext():
        if step:
            logger.info(f"Found {len(values):,} rows to upsert into {table.name}.")
        counts = _upsert_batches(db, model, table, values, conflict_columns, data_columns,
                                 batch_size, refresh_columns)
        if step:
            logger.info(f"Inserted {counts['inserted']:,} new rows to {table.name}.")
            logger.info(f"Updated {counts['updated']:,} changed rows in {table.name}.")
            logger.info(f"Left {counts['unchanged']:,} rows unchanged in {table.name}.")
    return counts


def _upsert_batches(db, model, table, values, conflict_columns, data_columns,
                    batch_size, refresh_columns) -> dict:
    """The batched statements behind ``conditional_upsert``."""
    inserted = updated = unchanged = 0
    for start in range(0, len(values), batch_size):
        batch = values[start:start + batch_size]
        stmt = pg_insert(model).values(batch)
        upsert = stmt.on_conflict_do_update(
            index_elements=conflict_columns,
            set_={
                **{column: stmt.excluded[column] for column in data_columns},
                **{column: stmt.excluded[column] for column in (refresh_columns or [])},
                'upd_op_id': stmt.excluded.upd_op_id,
            },
            where=or_(*[
                table.c[column].is_distinct_from(stmt.excluded[column])
                for column in data_columns
            ]),
        ).returning(literal_column('xmax'))

        result = db.execute(upsert).fetchall()
        batch_inserted = sum(1 for (xmax,) in result if int(xmax) == 0)
        inserted += batch_inserted
        updated += len(result) - batch_inserted
        unchanged += len(batch) - len(result)

    return {'inserted': inserted, 'updated': updated, 'unchanged': unchanged}
