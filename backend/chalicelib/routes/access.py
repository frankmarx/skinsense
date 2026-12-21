"""
Route access policy: the single source of truth for who may call each
route (see docs/flows/sign-in.md).

Every route must declare a level here:

- ``admin``: requires a valid Cognito ID token (API Gateway returns 401 for
  a missing/invalid token via the CognitoUserPoolAuthorizer attached in
  ``route_registry.py``) AND membership in the Cognito group ``admin``
  (checked by :func:`require_admin_group`, which returns 403 otherwise).
- ``user``: requires a valid Cognito ID token from any signed-in user (same
  authorizer; :func:`require_signed_in` also returns 401 when the request
  reached the handler without claims, e.g. under ``chalice local``).
- ``public``: callable without authentication. Only what the login page
  needs before anyone is signed in (``GET /config``).

``validate_route_access(app)`` runs at app import time (called from
``register_all_routes``) and fails loudly if any registered route has no
declared level, ROUTE_ACCESS names a route that is not registered, or a
route's authorizer doesn't match its level.
"""
import logging
from functools import wraps

from chalice import CognitoUserPoolAuthorizer, Response

from chalicelib.utils.config import (
    get_aws_account_id,
    get_cognito_user_pool_id,
)

logger = logging.getLogger('chalice')

# Cognito group that grants admin access.
ADMIN_GROUP = 'admin'

# Access levels that need a signed-in user (the Cognito authorizer).
AUTHENTICATED_LEVELS = {'admin', 'user'}

# Access level per route, keyed '<METHOD> <path>'.
ROUTE_ACCESS = {
    'POST /events/sync': 'admin',
    'GET /logs': 'admin',
    'GET /logs/managers/{manager_id}': 'admin',
    'GET /config': 'public',
    'GET /me': 'user',
    'PATCH /me/settings': 'user',
    'GET /skin-data/items': 'user',
    'POST /skin-data/items/lookup': 'user',
}


def build_cognito_authorizer():
    """
    Builds the Cognito user pool authorizer attached to every admin and
    user route.

    The user pool ARN is built per stage from COGNITO_USER_POOL_ID
    (env var or the stage's secret) and AWS_ACCOUNT_ID (config.json). With
    it attached, API Gateway validates the JWT on every request to the
    route: a missing or invalid token gets 401 before the Lambda runs. On
    admin routes an authenticated non-admin still reaches the handler,
    where ``require_admin_group`` returns 403.

    Raises:
        RuntimeError: If the pool ID or account ID is not configured —
            deploying without them would silently expose signed-in routes.
    """
    pool_id = get_cognito_user_pool_id()
    if not pool_id:
        raise RuntimeError(
            "COGNITO_USER_POOL_ID is not configured for this stage; the "
            "Cognito authorizer cannot be built. Set it in .chalice/config.json "
            "(see docs/flows/sign-in.md)."
        )
    account_id = get_aws_account_id()
    if not account_id:
        raise RuntimeError(
            "AWS_ACCOUNT_ID is not configured for this stage; the Cognito "
            "user pool ARN cannot be built. Set it in .chalice/config.json."
        )
    region = pool_id.split('_', 1)[0]
    provider_arn = (
        f"arn:aws:cognito-idp:{region}:{account_id}:userpool/{pool_id}"
    )
    return CognitoUserPoolAuthorizer(
        'CognitoAuthorizer', provider_arns=[provider_arn]
    )


def request_claims(app) -> dict:
    """The Cognito claims API Gateway attached to the request ({} if none)."""
    context = getattr(app.current_request, 'context', None) or {}
    authorizer = context.get('authorizer') or {}
    return authorizer.get('claims') or {}


def _error(status_code: int, message: str) -> Response:
    return Response(
        body={"status": "error", "message": message},
        status_code=status_code,
        headers={"Content-Type": "application/json"},
    )


def claim_groups(claims: dict) -> list[str]:
    """
    Extracts the group list from Cognito claims.

    API Gateway flattens ``cognito:groups`` into a comma-separated string
    (e.g. 'admin,devs'); a list is also accepted for safety.
    """
    groups = claims.get('cognito:groups')
    if groups is None:
        return []
    if isinstance(groups, str):
        return [g.strip() for g in groups.split(',') if g.strip()]
    if isinstance(groups, (list, tuple)):
        return [str(g) for g in groups]
    return []


def require_admin_group(handler):
    """
    Decorator for admin route handlers: enforces the Cognito ``admin``
    group on top of the authorizer's token check.

    Reads ``cognito:groups`` from
    ``app.current_request.context['authorizer']['claims']``. Authenticated
    users without the group — and requests whose claims are missing
    entirely — get a 403 JSON error; requests with a valid token and the
    group proceed into the handler. A missing or invalid token never
    reaches this code: API Gateway's Cognito authorizer already returned
    401.
    """
    @wraps(handler)
    def wrapper(app, *args, **kwargs):
        groups = claim_groups(request_claims(app))

        if ADMIN_GROUP not in groups:
            logger.warning(
                "Admin route denied: user claims lack the '%s' group "
                "(groups: %r).", ADMIN_GROUP, groups,
            )
            return _error(
                403,
                f"Forbidden: membership in the '{ADMIN_GROUP}' Cognito "
                "group is required.",
            )
        return handler(app, *args, **kwargs)
    return wrapper


def require_signed_in(handler):
    """
    Decorator for user route handlers: returns 401 unless the request
    carries the claims of a signed-in Cognito user (a ``sub``).

    Deployed, API Gateway's authorizer already rejected a missing or invalid
    token, so this is a second check: it keeps a route safe if its
    authorizer is ever dropped, and it is the check that applies under
    ``chalice local``, which forwards requests without a token.
    """
    @wraps(handler)
    def wrapper(app, *args, **kwargs):
        if not request_claims(app).get('sub'):
            return _error(401, "Unauthorized: sign in to use this route.")
        return handler(app, *args, **kwargs)
    return wrapper


def validate_route_access(app) -> None:
    """
    Fails loudly unless every registered route has a declared access level
    and the authorizer that level needs.

    Called at import time from ``register_all_routes`` so an undeclared
    route breaks the deployment instead of shipping unprotected.

    Raises:
        RuntimeError: If a registered route has no ROUTE_ACCESS entry, or
            ROUTE_ACCESS declares a route that is not registered, or an
            admin/user route has no authorizer, or a public route has one.
    """
    registered = {}
    for path, methods in app.routes.items():
        for method, entry in methods.items():
            registered[f"{method} {path}"] = entry

    undeclared = sorted(set(registered) - set(ROUTE_ACCESS))
    if undeclared:
        raise RuntimeError(
            "Route(s) without a declared access level in "
            f"chalicelib.routes.access.ROUTE_ACCESS: {undeclared}. Add an "
            "entry ('admin', 'user' or 'public') for each route."
        )
    unknown = sorted(set(ROUTE_ACCESS) - set(registered))
    if unknown:
        raise RuntimeError(
            f"ROUTE_ACCESS declares route(s) that are not registered: "
            f"{unknown}. Remove the stale entries."
        )
    mismatched = sorted(
        route for route, entry in registered.items()
        if (ROUTE_ACCESS[route] in AUTHENTICATED_LEVELS) != (entry.authorizer is not None)
    )
    if mismatched:
        raise RuntimeError(
            "Route(s) whose authorizer doesn't match their access level: "
            f"{mismatched}. Admin and user routes need the Cognito "
            "authorizer; public routes must not have one."
        )
