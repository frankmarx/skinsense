import { apiBaseUrl } from '../api/apiBaseUrl';

/**
 * Cognito user pool calls, made straight to the public Cognito API with
 * fetch (no AWS SDK or Amplify, the same approach as charonrecords). None of
 * them need AWS credentials, only the app client ID, which is why the client
 * must have no secret. The pool and client IDs come from the public
 * GET /config, per stage, so nothing is built into the bundle.
 *
 * Sign-in uses USER_PASSWORD_AUTH (the app client must allow it). Tokens
 * live in localStorage; the ID token (1 hour) is refreshed with the refresh
 * token (30 days by default) when it is close to expiring.
 */

const STORAGE_KEY = 'skinsense.session';

// Cognito group that unlocks the admin pages (the backend checks it too).
export const ADMIN_GROUP = 'admin';

// Plain-language text for the errors people actually hit. Each entry matches
// the error type and, where one type covers several cases, part of
// Cognito's message.
const MESSAGES = [
  { code: 'UsernameExistsException', text: 'An account with that email already exists. Try signing in.' },
  {
    code: 'InvalidPasswordException',
    text: 'Password needs at least 8 characters, with upper and lower case letters, a number and a symbol.',
  },
  { code: 'CodeMismatchException', text: "That code doesn't match. Check the latest email and try again." },
  { code: 'ExpiredCodeException', text: 'That code has expired. Send a new one.' },
  { code: 'LimitExceededException', text: 'Too many tries. Wait a few minutes and try again.' },
  { code: 'TooManyRequestsException', text: 'Too many tries. Wait a few minutes and try again.' },
  { code: 'CodeDeliveryFailureException', text: "The code couldn't be emailed. Try again in a few minutes." },
  { code: 'NotAuthorizedException', match: 'SignUp is not permitted', text: 'Sign-up is closed for now.' },
  {
    code: 'NotAuthorizedException',
    match: 'current state',
    // Admin-created users keep FORCE_CHANGE_PASSWORD until their first sign-in.
    text: 'This account still has its temporary password. Sign in with it to set a new one.',
  },
  {
    code: 'NotAuthorizedException',
    match: 'USER_PASSWORD_AUTH',
    text: 'Sign-in is not enabled for this app yet (the app client needs ALLOW_USER_PASSWORD_AUTH).',
  },
  { code: 'NotAuthorizedException', text: 'Wrong email or password.' },
  { code: 'UserNotFoundException', text: 'Wrong email or password.' },
  {
    code: 'InvalidParameterException',
    match: 'no registered/verified email',
    text:
      "We couldn't send a code to that email. Check it's the email your account uses. " +
      'If it is, ask an admin to mark your email as verified.',
  },
  {
    code: 'UserNotConfirmedException',
    text: 'This account is not verified yet. Finish sign-up with the code we emailed you.',
  },
];

let configPromise = null;

/**
 * The stage's Cognito settings from GET /config, fetched once. A failed
 * attempt is forgotten so the next call retries.
 */
export function loadCognitoConfig() {
  if (!configPromise) {
    configPromise = (async () => {
      const response = await fetch(`${apiBaseUrl}/config`);
      if (!response.ok) throw new Error(`GET /config failed with status ${response.status}`);
      const { cognito_user_pool_id: userPoolId, cognito_client_id: clientId } = await response.json();
      if (!userPoolId || !clientId) throw new Error('GET /config returned no Cognito user pool or client ID');
      // Pool IDs start with their region: us-east-1_AbC123.
      return { userPoolId, clientId, region: userPoolId.split('_')[0] };
    })().catch((err) => {
      configPromise = null;
      throw err;
    });
  }
  return configPromise;
}

async function call(action, body) {
  const { region, clientId } = await loadCognitoConfig();
  let response;
  try {
    response = await fetch(`https://cognito-idp.${region}.amazonaws.com/`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/x-amz-json-1.1',
        'X-Amz-Target': `AWSCognitoIdentityProviderService.${action}`,
      },
      body: JSON.stringify({ ClientId: clientId, ...body }),
    });
  } catch {
    throw new Error("Couldn't reach Cognito. Check your connection and try again.");
  }

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const code = (data.__type ?? '').split('#').pop();
    const message = data.message ?? '';
    const entry = MESSAGES.find((m) => m.code === code && (!m.match || message.includes(m.match)));
    const error = new Error(entry?.text ?? (message || 'Something went wrong.'));
    error.code = code;
    throw error;
  }
  return data;
}

/** The pool's sign-in identifier: the email, trimmed and lowercased. */
export const toUsername = (email) => email.trim().toLowerCase();

// ---- Sign-up --------------------------------------------------------------

/**
 * Creates an unconfirmed user; Cognito emails a code. Returns
 * { destination, userConfirmed }.
 */
export async function signUp({ email, password, name }) {
  const username = toUsername(email);
  const attributes = [{ Name: 'email', Value: username }];
  if (name) attributes.push({ Name: 'name', Value: name });
  const data = await call('SignUp', { Username: username, Password: password, UserAttributes: attributes });
  return {
    destination: data.CodeDeliveryDetails?.Destination ?? username,
    userConfirmed: data.UserConfirmed,
  };
}

export function confirmSignUp({ email, code }) {
  return call('ConfirmSignUp', { Username: toUsername(email), ConfirmationCode: code.trim() });
}

export async function resendCode({ email }) {
  const data = await call('ResendConfirmationCode', { Username: toUsername(email) });
  return data.CodeDeliveryDetails?.Destination ?? toUsername(email);
}

// ---- Forgot password ------------------------------------------------------

/** Emails a reset code. Returns where it went (masked by Cognito). */
export async function forgotPassword({ email }) {
  const data = await call('ForgotPassword', { Username: toUsername(email) });
  return data.CodeDeliveryDetails?.Destination ?? toUsername(email);
}

export function confirmForgotPassword({ email, code, password }) {
  return call('ConfirmForgotPassword', {
    Username: toUsername(email),
    ConfirmationCode: code.trim(),
    Password: password,
  });
}

// ---- Sign-in and session --------------------------------------------------

function decodeClaims(jwt) {
  const payload = jwt.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
  const json = decodeURIComponent(
    atob(payload)
      .split('')
      .map((c) => `%${c.charCodeAt(0).toString(16).padStart(2, '0')}`)
      .join(''),
  );
  return JSON.parse(json);
}

function readSession() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY));
  } catch {
    return null;
  }
}

function saveSession(result, previous) {
  const session = {
    idToken: result.IdToken,
    // Refresh responses don't include a new refresh token; keep the old one.
    refreshToken: result.RefreshToken ?? previous?.refreshToken,
    expiresAt: decodeClaims(result.IdToken).exp * 1000,
  };
  localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  return session;
}

/** Quick, offline check used for redirects: is there a session to resume? */
export function hasSession() {
  return Boolean(readSession()?.refreshToken);
}

/**
 * Signs in with email and password. Returns null when signed in, or
 * { challenge: 'NEW_PASSWORD_REQUIRED', session, needsName } for a user an
 * admin created, who must set a new password first (completeNewPassword).
 */
export async function signIn({ email, password }) {
  const data = await call('InitiateAuth', {
    AuthFlow: 'USER_PASSWORD_AUTH',
    AuthParameters: { USERNAME: toUsername(email), PASSWORD: password },
  });
  if (data.AuthenticationResult) {
    saveSession(data.AuthenticationResult);
    return null;
  }
  if (data.ChallengeName === 'NEW_PASSWORD_REQUIRED') {
    let required = [];
    try {
      required = JSON.parse(data.ChallengeParameters?.requiredAttributes ?? '[]');
    } catch {
      required = [];
    }
    return {
      challenge: data.ChallengeName,
      session: data.Session,
      needsName: required.includes('userAttributes.name'),
    };
  }
  // MFA and other challenges aren't set up on the pool.
  throw new Error('This account needs a sign-in step this app does not support yet.');
}

/** Answers NEW_PASSWORD_REQUIRED from signIn and signs in. */
export async function completeNewPassword({ email, password, session, name }) {
  const responses = { USERNAME: toUsername(email), NEW_PASSWORD: password };
  if (name) responses['userAttributes.name'] = name;
  const data = await call('RespondToAuthChallenge', {
    ChallengeName: 'NEW_PASSWORD_REQUIRED',
    Session: session,
    ChallengeResponses: responses,
  });
  if (!data.AuthenticationResult) {
    throw new Error('This account needs a sign-in step this app does not support yet.');
  }
  saveSession(data.AuthenticationResult);
}

export function signOut() {
  localStorage.removeItem(STORAGE_KEY);
}

/**
 * A valid ID token, refreshed if it expires within a minute. Returns null
 * (and clears the session) when the user has to sign in again.
 */
export async function getIdToken() {
  const session = readSession();
  if (!session?.refreshToken) return null;
  if (session.expiresAt - Date.now() > 60_000) return session.idToken;

  try {
    const data = await call('InitiateAuth', {
      AuthFlow: 'REFRESH_TOKEN_AUTH',
      AuthParameters: { REFRESH_TOKEN: session.refreshToken },
    });
    return saveSession(data.AuthenticationResult, session).idToken;
  } catch (err) {
    // Keep the session through a network blip; drop it once Cognito says no.
    if (err.code) signOut();
    return null;
  }
}

/**
 * Name, email and admin flag from the ID token, or null when signed out.
 * isAdmin only decides what the UI shows; the backend checks the group.
 */
export async function getCurrentUser() {
  const token = await getIdToken();
  if (!token) return null;
  const claims = decodeClaims(token);
  const groups = claims['cognito:groups'] ?? [];
  return {
    name: claims.name ?? null,
    email: claims.email ?? null,
    emailVerified: claims.email_verified === true,
    isAdmin: Array.isArray(groups) && groups.includes(ADMIN_GROUP),
  };
}
