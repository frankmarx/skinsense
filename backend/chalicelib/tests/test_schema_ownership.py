"""
Only Alembic migrations create or change tables. If app code ran
``metadata.create_all()``, starting the backend would create new tables
before their migration, and the migration would then fail with
"relation already exists".
"""
import os
import re

BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
SKIP_DIRS = {'venv', 'migrations', 'tests', '.chalice', 'node_modules', '__pycache__'}
FORBIDDEN = re.compile(r'\.(create_all|drop_all)\(')


def test_no_app_code_creates_tables():
    offenders = []
    for root, dirs, files in os.walk(BACKEND):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith('.')]
        for name in files:
            if not name.endswith('.py'):
                continue
            path = os.path.join(root, name)
            with open(path) as f:
                for number, line in enumerate(f, 1):
                    if FORBIDDEN.search(line):
                        offenders.append(f"{os.path.relpath(path, BACKEND)}:{number}")
    assert not offenders, f"create_all/drop_all outside migrations: {offenders}"
