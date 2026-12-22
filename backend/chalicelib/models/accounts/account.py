from sqlalchemy import Boolean, Column, DateTime, Index, String, func, text
from sqlalchemy.dialects.postgresql import UUID

from chalicelib.db import Base


class Account(Base):
    """
    One row per Cognito user, keyed by our own ``account_id``.

    Cognito does sign-in and owns the password; this row is what the rest
    of the database points at (Stripe subscriptions will reference
    ``account_id``, see docs/flows/accounts.md). It lives in the
    ``accounts`` schema, apart from the skin data in ``skinsense``.

    ``cognito_sub`` is the user's immutable Cognito ID (the ``sub`` claim).
    ``email`` and ``name`` are copied from the ID token on every
    ``GET /me`` (see chalicelib.accounts.service.link_account); the email
    is lowercased. The email is indexed but not unique: a Cognito user that
    is deleted and signs up again keeps the email but gets a new ``sub``.

    ``night_mode`` (picked on /settings) and ``show_breakdown`` (whether
    /inventory shows its breakdown) are the user's settings.
    """
    __tablename__ = 'account'
    __table_args__ = (
        Index('idx_account_email', 'email'),
        {'schema': 'accounts'},
    )

    account_id = Column(
        UUID(as_uuid=True), primary_key=True,
        server_default=text('gen_random_uuid()'),
    )
    cognito_sub = Column(String, nullable=False, unique=True)
    email = Column(String, nullable=False)
    name = Column(String)
    night_mode = Column(Boolean, nullable=False, server_default=text('true'))
    show_breakdown = Column(Boolean, nullable=False, server_default=text('true'))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
