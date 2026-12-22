from chalice import BadRequestError, Response

from chalicelib.accounts.service import SETTINGS, link_account, save_settings
from chalicelib.db import SessionLocal
from chalicelib.routes.access import ADMIN_GROUP, claim_groups, request_claims, require_signed_in


def _error(message, status_code):
    return Response(
        body={"status": "error", "message": message},
        status_code=status_code,
        headers={"Content-Type": "application/json"},
    )


def serialize_settings(account):
    """The account's settings, as GET /me and PATCH /me/settings return them."""
    return {name: getattr(account, name) for name in SETTINGS}


def serialize_account(account, groups):
    """One account row as GET /me returns it."""
    return {
        "account_id": str(account.account_id),
        "email": account.email,
        "name": account.name,
        "is_admin": ADMIN_GROUP in groups,
        "created_at": account.created_at.isoformat(),
        "settings": serialize_settings(account),
    }


@require_signed_in
def get_me_handler(app):
    """
    GET /me: the signed-in user's account.

    Creates the ``accounts.account`` row on the first call and refreshes
    its email and name from the Cognito ID token after that (see
    chalicelib.accounts.service.link_account). Returns ``account_id``,
    ``email``, ``name``, ``is_admin`` (Cognito ``admin`` group),
    ``created_at`` and ``settings``. 400 if the token has no email. Never cached.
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


def _valid_settings(body):
    """Whether a PATCH /me/settings body names at least one setting, and only settings, as booleans."""
    return (
        isinstance(body, dict)
        and bool(body)
        and all(name in SETTINGS and isinstance(value, bool) for name, value in body.items())
    )


@require_signed_in
def update_settings_handler(app):
    """
    PATCH /me/settings: saves the signed-in user's settings.

    Body: the settings to change, e.g. ``{"night_mode": false}``; any left
    out keep their value. Returns all the settings. 400 for an empty body,
    an unknown setting or a value that isn't a boolean; 404 if the account
    has no row yet (GET /me creates it).
    """
    try:
        body = app.current_request.json_body
    except BadRequestError:
        body = None
    if not _valid_settings(body):
        return _error(f"Body must set one or more of {', '.join(SETTINGS)} to true or false.", 400)

    with SessionLocal() as db:
        account = save_settings(db, sub=request_claims(app)['sub'], changes=body)
        if account is None:
            return _error("No account yet. Reload the page and try again.", 404)
        settings = serialize_settings(account)

    return Response(
        body=settings,
        status_code=200,
        headers={"Content-Type": "application/json"},
    )
