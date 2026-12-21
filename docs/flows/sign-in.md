# Sign-in

How a user gets from the login form to an authorized API call, and what happens when a token is rejected. [Diagram](sign-in.html). The Cognito pool settings and adding users are in [integrations/aws.md](../integrations/aws.md#cognito).

Every page except `/sign-in`, `/sign-up` and `/forgot-password` needs a signed-in user, and every API route except `GET /config` needs a signed-in user's token. The account pages themselves and the `accounts.account` row are in [accounts.md](accounts.md). The Control Center (run controls, run log, pipeline health) is for members of the `admin` group only.

## Steps

1. **Runtime config.** `frontend/src/auth/cognito.js` calls the public `GET /config` once, which returns the stage's `cognito_user_pool_id` and `cognito_client_id`. The region comes from the pool ID.
2. **Login.** A signed-out visitor to any other page is sent to `/sign-in?next=<page>`. The page calls Cognito's API directly with `fetch` (`USER_PASSWORD_AUTH`, no Amplify or AWS SDK, the same as charonrecords) and keeps the ID and refresh tokens in localStorage. The ID token lasts an hour and is refreshed with the refresh token (30 days) a minute before it expires. A user an admin created gets a "Set a new password" step first. `AuthProvider` (`frontend/src/auth/AuthProvider.jsx`) holds the signed-in user for the whole app.
3. **Admin pages.** Control Center in the profile menu and the `/admin/...` pages are offered only when the ID token's `cognito:groups` includes `admin`; anyone else who opens an admin URL is sent to `/`. This only hides UI; the backend checks the group itself. The Control Center is a separate chunk, loaded when an admin opens it.
4. **Authenticated requests.** `frontend/src/api/authFetch.js` sends `Authorization: Bearer <ID token>` on every API call except `GET /config`. It uses the ID token because it carries `cognito:groups`, and the API Gateway authorizer has no OAuth scopes configured. A session that can't be refreshed is treated as a 401 before sending anything.
5. **API Gateway.** The Cognito authorizer rejects a missing, invalid or expired token with 401 before the Lambda runs.
6. **Backend check.** Every route declares an access level in `ROUTE_ACCESS` (`backend/chalicelib/routes/access.py`):
   - `admin`: Cognito authorizer and `require_admin_group` (403 without the `admin` group).
   - `user`: Cognito authorizer and `require_signed_in` (401 without a signed-in user's claims).
   - `public`: no auth. Only `GET /config`, which the sign-in pages need.

   `validate_route_access` runs at import time and fails the deploy if a route has no level, or if its authorizer doesn't match its level.

## Errors the user sees

| Status | Meaning | Frontend behaviour |
|---|---|---|
| 401 | Token missing, invalid or expired | Signs out and goes to `/sign-in` with "Your session has expired" |
| 403 | Valid token, but not in the `admin` group (admin routes) | Shows "Your account isn't in the admin group" and a sign-out button; no retries |
| other | Backend error | Shows the backend's `message` field |
| none | Network failure | "Couldn't reach the API" |

A deployed 401 only reaches the frontend as a 401 because the deploy adds CORS headers to API Gateway's own responses ([integrations/aws.md](../integrations/aws.md#api-gateway)); without them the browser reports it as a network error.

## Running locally

`chalice local` doesn't verify tokens: it decodes the JWT without checking the signature or expiry, and never returns 401 itself. A request with no token reaches the handler without claims, so admin routes return 403 and user routes return 401 (from `require_signed_in`). Test the authorizer's 401 path against a deployed stage.
