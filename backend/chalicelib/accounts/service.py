"""
Accounts in Postgres. Cognito does sign-in; ``accounts.account`` keeps one
row per Cognito user (by its ``sub``) so later tables, such as Stripe
subscriptions, can point at it.

    link_account   GET /me: create the caller's row, or refresh its email
                   and name from the ID token. One statement.
    save_settings  PATCH /me/settings: store the caller's settings.
"""
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert

from chalicelib.models.accounts.account import Account

#: The account columns that are the user's settings. All are true or false.
SETTINGS = ('night_mode', 'show_breakdown')


def link_account(db, *, sub: str, email: str, name: str | None) -> Account:
    """
    Upserts the account for a verified Cognito ID token and returns it.

    Matches on ``cognito_sub``. ``email`` is lowercased. ``updated_at``
    only moves when the email or name actually changed, so it says when
    the profile last changed, not when the user last opened the app.
    Commits.
    """
    profile = {'email': email.strip().lower(), 'name': (name or '').strip() or None}
    stmt = insert(Account).values(cognito_sub=sub, **profile)
    stmt = stmt.on_conflict_do_update(
        index_elements=[Account.cognito_sub],
        set_={**profile, 'updated_at': func.now()},
        where=(
            Account.email.is_distinct_from(stmt.excluded.email)
            | Account.name.is_distinct_from(stmt.excluded.name)
        ),
    )
    db.execute(stmt)
    db.commit()
    return db.query(Account).filter(Account.cognito_sub == sub).one()


def save_settings(db, *, sub: str, changes: dict[str, bool]) -> Account | None:
    """
    Stores ``changes`` (names from SETTINGS; the others keep their value) on
    the account with this ``cognito_sub`` and returns it, or None if there is
    no such account (GET /me creates it).

    ``updated_at`` stays put: it tracks the profile, not settings. Commits.
    """
    account = db.query(Account).filter(Account.cognito_sub == sub).one_or_none()
    if account is None:
        return None
    for name, value in changes.items():
        setattr(account, name, value)
    db.commit()
    return account
