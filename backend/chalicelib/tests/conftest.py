import os
import boto3
import pytest
from dotenv import load_dotenv

# backend/.env supplies API keys for live tests (CSFLOAT_API_KEY).
base_dir = os.path.dirname(__file__)
load_dotenv(os.path.join(base_dir, '..', '..', '.env'))

# The only database tests use is the throwaway local Postgres that
# `make test-local` starts (TEST_DB_URL, see dev-scripts/local-test-db.sh).
# Without it, DB_URL points nowhere, so a DB_URL in .env or the dev secret is
# never used by accident, and db tests are skipped.
NO_TEST_DB = 'postgresql://postgres@no-test-db.invalid/run-make-test-local'
os.environ['DB_URL'] = os.environ.get('TEST_DB_URL') or NO_TEST_DB
# boto3 clients are built at import time; moto mocks every call.
os.environ.setdefault('AWS_DEFAULT_REGION', 'us-east-1')

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool


def pytest_configure(config):
    config.addinivalue_line("markers", "db: needs the local test Postgres (make test-local)")
    config.addinivalue_line("markers", "live: calls a real marketplace API")


def pytest_collection_modifyitems(items):
    """Marks every test that uses the db_session fixture (directly or through
    another fixture) as ``db``, so ``-m "not db and not live"`` runs the
    tests that need no database or network. Without ``make test-local``,
    db tests are skipped."""
    skip = pytest.mark.skip(reason="needs the local test Postgres: run it with make test-local")
    for item in items:
        if 'db_session' in getattr(item, 'fixturenames', ()):
            item.add_marker(pytest.mark.db)
            if os.environ['DB_URL'] == NO_TEST_DB:
                item.add_marker(skip)


@pytest.fixture(scope='session')
def test_engine():
    """The tests' own engine. The app's engine holds one connection
    (chalicelib/db.py), so a test session open on it would block the code
    under test; test data must be committed to be seen by that code."""
    engine = create_engine(os.environ['DB_URL'], poolclass=NullPool)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(test_engine):
    """Provides a database session on the tests' own connection."""
    with Session(test_engine, autoflush=False) as session:
        yield session


@pytest.fixture
def mock_s3(monkeypatch):
    """
    Mocks the bronze S3 bucket with moto for the duration of a test.

    Creates the bucket named by S3_BRONZE_BUCKET (defaulting to the dev
    bucket name) and yields its name, so tests never touch real AWS.
    """
    from moto import mock_aws

    bucket = os.environ.get('S3_BRONZE_BUCKET') or 'skinsense-raw-data-dev'
    monkeypatch.setenv('S3_BRONZE_BUCKET', bucket)
    with mock_aws():
        boto3.client('s3').create_bucket(Bucket=bucket)
        yield bucket
