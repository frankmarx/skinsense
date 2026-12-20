from contextlib import contextmanager
from functools import lru_cache, wraps

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from chalicelib.utils.config import get_db_url

# Models import Base; it needs no database.
Base = declarative_base()

# Unbound: each session binds to the engine on first use (see SessionLocal),
# so importing this module never reads DB_URL or Secrets Manager. Tests that
# don't touch the database can then run without AWS or a Neon branch.
_session_factory = sessionmaker(autocommit=False, autoflush=False)


# Connection pool sized for Lambda + Neon (see docs/integrations/neon.md):
# - one connection per container: a Lambda serves one request at a time and
#   sessions are never nested, so overflow would only use up Neon's limit;
# - pre-ping, so a warm container whose connection Neon closed while compute
#   was suspended reconnects instead of failing with OperationalError;
# - recycle after 5 minutes, Neon's default suspend timeout.
ENGINE_OPTIONS = {
    "pool_pre_ping": True,
    "pool_size": 1,
    "max_overflow": 0,
    "pool_recycle": 300,
}


@lru_cache(maxsize=1)
def get_engine():
    """The SQLAlchemy engine, created on first call from get_db_url()."""
    db_url = get_db_url()
    if not db_url:
        raise ValueError("DB_URL is not set.")
    return create_engine(db_url, **ENGINE_OPTIONS)


def SessionLocal():
    """A new session bound to the engine. Use as ``with SessionLocal() as db:``."""
    return _session_factory(bind=get_engine())


@contextmanager
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def db_transaction(func):
    """
    Decorator to wrap a function in a database transaction session.
    Automatically commits on success and rolls back on failure.
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        with get_db() as db:
            try:
                # Inject 'db' session into the decorated function if not already passed
                if 'db' not in kwargs:
                    kwargs['db'] = db
                result = func(*args, **kwargs)
                db.commit()
                return result
            except Exception as e:
                db.rollback()
                raise e
    return wrapper

