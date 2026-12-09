import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Authenticator } from '@aws-amplify/ui-react';
import { fetchAuthSession } from 'aws-amplify/auth';
import '@aws-amplify/ui-react/styles.css';
import './authenticator.css';
import { configureAmplify } from './configureAmplify';

// Cognito group that unlocks the admin panel (the backend checks it too).
const ADMIN_GROUP = 'admin';

/**
 * Gates the whole app behind the Cognito login. Configures Amplify from the
 * public GET /config, shows the sign-in form until someone is signed in,
 * then renders `children({ user, email, isAdmin, signOut, sessionExpired })`.
 *
 * Sign-up is hidden: users are created manually in the Cognito console and
 * go through the Authenticator's forced password change on first login.
 *
 * `isAdmin` (from the ID token's cognito:groups) only decides what the UI
 * shows; every API route checks the token and group itself.
 */
export function AuthGate({ children }) {
  const [configState, setConfigState] = useState({ status: 'loading', error: null });
  // Short message shown above the sign-in form, e.g. after a 401.
  const [notice, setNotice] = useState(null);

  const loadConfig = useCallback(() => {
    setConfigState({ status: 'loading', error: null });
    configureAmplify()
      .then(() => setConfigState({ status: 'ready', error: null }))
      .catch((err) => setConfigState({ status: 'error', error: err.message }));
  }, []);

  useEffect(() => {
    loadConfig();
  }, [loadConfig]);

  const components = useMemo(
    () => ({
      Header: () => (
        <div style={styles.brand}>
          <span aria-hidden="true">🏷️</span> skinsense
        </div>
      ),
      SignIn: {
        Header: () =>
          notice ? (
            <p role="alert" style={styles.notice}>
              {notice}
            </p>
          ) : null,
      },
    }),
    [notice],
  );

  if (configState.status === 'loading') {
    return <p style={styles.status}>Loading sign-in…</p>;
  }

  if (configState.status === 'error') {
    return (
      <section style={styles.status}>
        <p role="alert">Couldn't load the sign-in configuration: {configState.error}</p>
        <button onClick={loadConfig} style={styles.button}>
          Retry
        </button>
      </section>
    );
  }

  return (
    <div style={styles.wrapper}>
      <Authenticator hideSignUp loginMechanisms={['email']} components={components}>
        {({ signOut, user }) => (
          <SignedIn user={user} signOut={signOut} setNotice={setNotice}>
            {children}
          </SignedIn>
        )}
      </Authenticator>
    </div>
  );
}

/** Reads the signed-in user's email and groups, then renders the app. */
function SignedIn({ user, signOut, setNotice, children }) {
  const [session, setSession] = useState({ email: null, isAdmin: false });
  const signingOut = useRef(false);

  useEffect(() => {
    setNotice(null);
    fetchAuthSession()
      .then((result) => {
        const payload = result.tokens?.idToken?.payload ?? {};
        const groups = payload['cognito:groups'] ?? [];
        setSession({
          email: payload.email ?? null,
          isAdmin: Array.isArray(groups) && groups.includes(ADMIN_GROUP),
        });
      })
      .catch(() => {});
    // Once per sign-in.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Signs out back to the login form with a short notice (after a 401).
  const sessionExpired = useCallback(
    (message = 'Your session has expired. Please sign in again.') => {
      if (signingOut.current) return;
      signingOut.current = true;
      setNotice(message);
      signOut();
    },
    [setNotice, signOut],
  );

  return children({
    user,
    email: session.email ?? user?.signInDetails?.loginId ?? user?.username,
    isAdmin: session.isAdmin,
    signOut,
    sessionExpired,
  });
}

const styles = {
  wrapper: { minHeight: '100vh' },
  status: { padding: '24px' },
  brand: {
    padding: '48px 0 16px',
    textAlign: 'center',
    fontSize: '22px',
    fontWeight: 700,
    color: 'var(--text-primary)',
  },
  notice: {
    padding: '16px 32px 0',
    color: 'var(--text-primary)',
    fontSize: '14px',
  },
  button: {
    marginTop: '12px',
    padding: '6px 12px',
    border: '1px solid var(--border-color)',
    borderRadius: '6px',
    background: 'var(--bg-secondary)',
    color: 'var(--text-primary)',
    cursor: 'pointer',
  },
};
