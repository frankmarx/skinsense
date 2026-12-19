# Sign-in

How a user gets from the login form to an authorized API call, and what happens when a token is rejected. [Diagram](sign-in.html). The Cognito pool settings and adding users are in [integrations/aws.md](../integrations/aws.md#cognito).

The whole app sits behind the login: nothing but the sign-in form renders until someone signs in, and every API route except `GET /config` needs a signed-in user's token. The admin console (run controls, run log, pipeline health) is for members of the `admin` group only.

## Steps

1. **Runtime config.** `frontend/src/auth/AuthGate.jsx` calls the public `GET /config`, which returns the stage's `cognito_user_pool_id` and `cognito_client_id`, and runs `Amplify.configure(...)` once.
2. **Login.** `<Authenticator hideSignUp loginMechanisms={['email']}>` wraps the whole app and shows the sign-in form (email and password, no sign-up). It also handles the first-login password change and "Forgot your password?". The reset steps go through `frontend/src/auth/passwordReset.js`, which trims the email and replaces Cognito's errors with messages that say what to do.
3. **Admin pages.** The admin (sliders) button and the `/admin/...` pages are offered only when the ID token's `cognito:groups` includes `admin`; anyone else who opens an admin URL is sent to `/`. This only hides UI; the backend checks the group itself. The admin console is a separate chunk, loaded when an admin opens it. The URL survives sign-in, so a bookmarked page opens after the login form.
4. **Authenticated requests.** `frontend/src/api/authFetch.js` sends `Authorization: Bearer <ID token>` on every API call except `GET /config`. It uses the ID token because it carries `cognito:groups`, and the API Gateway authorizer has no OAuth scopes configured. An expired session that can't be refreshed is treated as a 401 before sending anything.
5. **API Gateway.** The Cognito authorizer rejects a missing, invalid or expired token with 401 before the Lambda runs.
6. **Backend check.** Every route declares an access level in `ROUTE_ACCESS` (`backend/chalicelib/routes/access.py`):
   - `admin`: Cognito authorizer and `require_admin_group` (403 without the `admin` group).
   - `user`: Cognito authorizer and `require_signed_in` (401 without a signed-in user's claims).
   - `public`: no auth. Only `GET /config`, which the login page needs.

   `validate_route_access` runs at import time and fails the deploy if a route has no level, or if its authorizer doesn't match its level.

## Errors the user sees

| Status | Meaning | Frontend behaviour |
|---|---|---|
| 401 | Token missing, invalid or expired | Signs out and returns to the login form with "Your session has expired" |
| 403 | Valid token, but not in the `admin` group (admin routes) | Shows "Your account isn't in the admin group" and a sign-out button; no retries |
| other | Backend error | Shows the backend's `message` field |
| none | Network failure | "Couldn't reach the API" |

A deployed 401 only reaches the frontend as a 401 because the deploy adds CORS headers to API Gateway's own responses ([integrations/aws.md](../integrations/aws.md#api-gateway)); without them the browser reports it as a network error.

## Running locally

`chalice local` doesn't verify tokens: it decodes the JWT without checking the signature or expiry, and never returns 401 itself. A request with no token reaches the handler without claims, so admin routes return 403 and user routes return 401 (from `require_signed_in`). Test the authorizer's 401 path against a deployed stage.
