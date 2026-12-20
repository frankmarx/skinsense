from sqlalchemy import text

from chalicelib.db import ENGINE_OPTIONS, SessionLocal, get_engine


def test_engine_pool_fits_lambda_and_neon():
    """One pre-pinged, recycled connection per Lambda container."""
    pool = get_engine().pool
    assert pool.size() == 1
    assert pool._max_overflow == 0
    assert pool._pre_ping is True
    assert pool._recycle == ENGINE_OPTIONS["pool_recycle"]


def test_session_reconnects_after_the_server_closes_the_connection(db_session):
    """Neon closes connections when compute suspends; the next request on a
    warm container must get a fresh one instead of an OperationalError."""
    with SessionLocal() as db:
        pid = db.execute(text("SELECT pg_backend_pid()")).scalar()

    db_session.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})

    with SessionLocal() as db:
        new_pid = db.execute(text("SELECT pg_backend_pid()")).scalar()
    assert new_pid != pid
