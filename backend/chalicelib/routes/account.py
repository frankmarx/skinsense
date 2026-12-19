from chalice import Response

from chalicelib.accounts.service import link_account
from chalicelib.db import SessionLocal
from chalicelib.routes.access import ADMIN_GROUP, claim_groups, request_claims, require_signed_in


def _error(message, status_code):
    return Response(
        body={"status": "error", "message": message},
        status_code=status_code,
        headers={"Content-Type": "application/json"},
    )


def serialize_account(account, groups):
    """One account row as GET /me returns it."""
    return {
        "account_id": str(account.account_id),
        "email": account.email,
        "name": account.name,
        "is_admin": ADMIN_GROUP in groups,
        "created_at": account.created_at.isoformat(),
    }


@require_signed_in
def get_me_handler(app):
    """
    GET /me: the signed-in user's account.

    Creates the ``accounts.account`` row on the first call and refreshes
    its email and name from the Cognito ID token after that (see
    chalicelib.accounts.service.link_account). Returns ``account_id``,
    ``email``, ``name``, ``is_admin`` (Cognito ``admin`` group) and
    ``created_at``. 400 if the token has no email. Never cached.
    """
    claims = request_claims(app)
    email = claims.get('email')
    if not email:
        return _error("Your sign-in token has no email address.", 400)

    with SessionLocal() as db:
        account = link_account(db, sub=claims['sub'], email=email, name=claims.get('name'))
        body = serialize_account(account, claim_groups(claims))

    return Response(
        body=body,
        status_code=200,
        headers={"Content-Type": "application/json", "Cache-Control": "no-store"},
    )
