import os
import boto3
import pytest
from dotenv import load_dotenv

# Load base .env first, then .env.test with override so test-specific
# values (e.g. DB_URL pointing to a test DB branch) take precedence.
base_dir = os.path.dirname(__file__)
load_dotenv(os.path.join(base_dir, '..', '.env'))
load_dotenv(os.path.join(base_dir, '.env.test'), override=True)

# TEST_DB_URL (set by `make test-local`, see dev-scripts/local-test-db.sh)
# points the suite at a throwaway local Postgres, ahead of .env.test.
if os.environ.get('TEST_DB_URL'):
    os.environ['DB_URL'] = os.environ['TEST_DB_URL']

from chalicelib.db import get_db


def pytest_configure(config):
    config.addinivalue_line("markers", "db: needs the Neon test branch (DB_URL in .env.test)")
    config.addinivalue_line("markers", "live: calls a real marketplace API")


def pytest_collection_modifyitems(items):
    """Marks every test that uses the db_session fixture (directly or through
    another fixture) as ``db``, so ``-m "not db and not live"`` runs the
    tests that need no database or network."""
    for item in items:
        if 'db_session' in getattr(item, 'fixturenames', ()):
            item.add_marker(pytest.mark.db)


@pytest.fixture
def db_session():
    """Provides a database session."""
    with get_db() as session:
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
