# Login (Cognito)

The whole app sits behind a Cognito login: nothing but the sign-in form renders until someone signs in, and every API route except `GET /config` needs a signed-in user's token. The admin panel (run controls, run log, pipeline health) is for members of the `admin` group only.

## How it works

1. **Runtime config.** `frontend/src/auth/AuthGate.jsx` calls the public `GET /config`, which returns `cognito_user_pool_id` and `cognito_client_id`, and runs `Amplify.configure(...)` once. **No Amplify CLI, no `amplify/` folder, no `aws-exports.js`, and no build-time Cognito env vars**: each stage's IDs come from its own backend.
2. **Login.** `<Authenticator hideSignUp loginMechanisms={['email']}>` wraps the whole app and shows the sign-in form (email + password, no sign-up). First-login forced password change and "Forgot your password?" are handled by the Authenticator. The reset steps go through `frontend/src/auth/passwordReset.js`, which trims the email and replaces Cognito's errors with messages that say what to do. The pool settings reset needs are in the [README](../README.md#adding-a-user-or-admin).
3. **Admin toggle.** The admin (gear) button shows only when the ID token's `cognito:groups` includes `admin`. This only hides UI; the backend checks the group itself. The admin console is a separate chunk, loaded when an admin opens it.
4. **Authenticated requests.** `frontend/src/api/authFetch.js` sends `Authorization: Bearer <ID token>` on every API call except `GET /config`. The **ID token** is used because it carries `cognito:groups`, and the API Gateway authorizer has no OAuth scopes configured.
5. **Backend check.** Every route declares an access level in `ROUTE_ACCESS` (`backend/chalicelib/routes/access.py`):
   - `admin` — Cognito authorizer + `require_admin_group` (403 without the `admin` group).
   - `user` — Cognito authorizer + `require_signed_in` (401 without a signed-in user's claims).
   - `public` — no auth. Only `GET /config`, which the login page needs.

   `validate_route_access` runs at import time and fails the deploy if a route has no level, or if its authorizer doesn't match its level (an `admin`/`user` route without the authorizer, or a `public` route with one).

| Status | Meaning | Frontend behaviour |
|---|---|---|
| **401** | Token missing, invalid or expired (rejected by API Gateway before the Lambda runs) | Signs out and returns to the login form with "Your session has expired" |
| **403** | Valid token, but the user isn't in the `admin` group (admin routes) | Shows "Your account isn't in the admin group" plus a sign-out button; no retries |
| other | Backend error | Shows the backend's `message` field |

> **Deployed 401s and CORS:** Chalice doesn't add CORS headers to API Gateway's own responses (such as the authorizer's 401), so `make deploy-dev`/`make deploy-prod` add them afterwards with `dev-scripts/apply-gateway-responses.py`. Without that step the browser reports a deployed 401 as a network error. `authFetch` also treats an expired session that can't be refreshed as a 401 before sending anything. Any other network failure shows as "Couldn't reach the API".
>
> **`chalice local` doesn't verify tokens:** it decodes the JWT without checking the signature or expiry, and it never returns 401 itself. A request with no token reaches the handler without claims: admin routes return 403 and user routes return 401 (from `require_signed_in`). Test the authorizer's 401 path against a deployed stage.

## Adding a user or admin

See the [README](../README.md#adding-a-user-or-admin).

## Deploy note

`build_cognito_authorizer()` runs **at import time** (from `register_all_routes`), so `chalice deploy` (and `chalice local`) must be able to resolve `COGNITO_USER_POOL_ID`, set for each stage in `.chalice/config.json`. If it's missing, the deploy fails with a `RuntimeError`. **This is intentional:** deploying admin and user routes without an authorizer would leave them unprotected. `AWS_ACCOUNT_ID` must be set for the same reason.
