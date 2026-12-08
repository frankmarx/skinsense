import { fetchAuthSession } from 'aws-amplify/auth';
import { apiBaseUrl } from './apiBaseUrl';

/**
 * Error thrown by adminFetch for any non-2xx response (or a missing/expired
 * session, reported as status 401). `status` is the HTTP status, or 0 when the
 * request never got a response (network failure or a CORS rejection).
 */
export class AdminApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = 'AdminApiError';
    this.status = status;
  }
}

/**
 * Returns the current Cognito ID token, refreshing it if needed.
 *
 * The ID token (not the access token) is sent because it carries the
 * `cognito:groups` claim the backend checks, and the API Gateway Cognito
 * authorizer has no OAuth scopes configured.
 */
async function getIdToken() {
  let session;
  try {
    session = await fetchAuthSession();
  } catch {
    session = null;
  }
  const idToken = session?.tokens?.idToken;
  // fetchAuthSession refreshes an expired token when it can; if the refresh
  // token is gone or expired, tokens come back undefined. Also guard against
  // an expired token so we don't send one API Gateway will reject.
  const exp = idToken?.payload?.exp;
  if (!idToken || (exp && exp * 1000 <= Date.now())) {
    throw new AdminApiError(401, 'Your session has expired. Please sign in again.');
  }
  return idToken.toString();
}

/**
 * fetch() for admin routes: sends `Authorization: Bearer <ID token>` and
 * parses the JSON body. Throws AdminApiError on any failure:
 *   401 — missing/invalid/expired session (caller should sign out)
 *   403 — signed in but not in the Cognito `admin` group
 *   other — the backend's `message` field when present
 *
 * Public routes (/skin-data/items, /config) must use plain fetch instead.
 */
export async function adminFetch(path, { headers, ...options } = {}) {
  const token = await getIdToken();

  let response;
  try {
    response = await fetch(`${apiBaseUrl}${path}`, {
      ...options,
      headers: { ...headers, Authorization: `Bearer ${token}` },
    });
  } catch {
    // API Gateway's own 401/403 responses carry no CORS headers, so the
    // browser surfaces them as a network error rather than a status code.
    throw new AdminApiError(
      0,
      "Couldn't reach the API (network or CORS error). If this keeps happening, sign out and back in.",
    );
  }

  let body = null;
  try {
    body = await response.json();
  } catch {
    // Non-JSON body; fall through with body = null.
  }

  if (!response.ok) {
    throw new AdminApiError(
      response.status,
      body?.message || `Request failed with status ${response.status}`,
    );
  }
  return body;
}
