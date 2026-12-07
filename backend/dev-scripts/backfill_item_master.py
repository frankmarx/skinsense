"""
One-off, idempotent backfill for skinsense.item_master.

Recomputes item_type, stat_track, and souvenir for every existing row from
its full_name using the fixed parse_market_hash_name (leading "★" is a
knife/glove marker; "StatTrak™" and "Souvenir" are prefixes that belong in
flags, not in item_type). Rows already matching the recomputed values are
left untouched, so re-running the script is safe (it converges to zero
changes). The item_id and lineage columns (ins_job_id/upd_job_id) are never
modified.

Run on the Neon DEV branch only — never production:

    venv/bin/python dev-scripts/backfill_item_master.py [--yes]

The database target is the DB_URL environment variable when set, otherwise
chalicelib/tests/.env.test (the dev branch per the repo workflow). There is
deliberately NO AWS Secrets Manager fallback: that resolves to production.
The resolved host is printed and confirmation is requested unless --yes is
passed.
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Make chalicelib importable when run as a plain script
sys.path.append(BASE_DIR)

from dotenv import load_dotenv

# Load local .env first so an explicitly exported DB_URL wins.
load_dotenv(os.path.join(BASE_DIR, '.env'))


def resolve_dev_branch_db_url() -> str:
    """
    Resolves the dev-branch database URL: the DB_URL environment variable
    when set, otherwise chalicelib/tests/.env.test's DB_URL (the Neon dev
    branch the test suite runs against). Refuses to run when neither is
    available — never falls back to AWS Secrets Manager (production).
    """
    url = os.environ.get('DB_URL')
    if url:
        return url

    test_env = os.path.join(BASE_DIR, 'chalicelib', 'tests', '.env.test')
    if os.path.exists(test_env):
        values = {}
        with open(test_env) as f:
            for line in f:
                key, sep, value = line.strip().partition('=')
                if sep and key == 'DB_URL':
                    values[key] = value
        if values.get('DB_URL'):
            return values['DB_URL']

    raise SystemExit(
        "Error: no DB_URL found in the environment or "
        "chalicelib/tests/.env.test. This script targets the dev branch "
        "only and has no production fallback."
    )


def main() -> None:
    assume_yes = '--yes' in sys.argv[1:]

    db_url = resolve_dev_branch_db_url()
    host = db_url.split('@')[1].split('/')[0] if '@' in db_url else db_url
    print(f"Target: DEV branch ({host})")
    print("Recomputing item_type, stat_track, and souvenir on item_master...")
    if not assume_yes:
        answer = input("Proceed? [y/N]: ").strip().lower()
        if answer not in ('y', 'yes'):
            print("Aborted.")
            return

    from sqlalchemy import create_engine, text
    from chalicelib.event_definition.helpers.csfloat_helpers import parse_market_hash_name

    engine = create_engine(db_url)
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT item_id, full_name, item_type, stat_track, souvenir "
            "FROM skinsense.item_master"
        )).all()

        checked = changed = 0
        for item_id, full_name, item_type, stat_track, souvenir in rows:
            new_type, _, _, new_stattrak, new_souvenir = parse_market_hash_name(full_name)
            checked += 1
            if (item_type, stat_track, souvenir) == (new_type, new_stattrak, new_souvenir):
                continue
            conn.execute(
                text(
                    "UPDATE skinsense.item_master "
                    "SET item_type = :item_type, stat_track = :stat_track, souvenir = :souvenir "
                    "WHERE item_id = :item_id"
                ),
                {
                    "item_type": new_type,
                    "stat_track": new_stattrak,
                    "souvenir": new_souvenir,
                    "item_id": item_id,
                },
            )
            changed += 1
            print(f"  updated {full_name!r}: item_type={new_type!r}, "
                  f"stat_track={new_stattrak}, souvenir={new_souvenir}")

    print(f"Done: {checked} row(s) checked, {changed} row(s) updated "
          f"(re-running is safe; a second pass updates nothing).")


if __name__ == '__main__':
    main()
