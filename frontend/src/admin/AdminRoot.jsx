import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Authenticator } from '@aws-amplify/ui-react';
import '@aws-amplify/ui-react/styles.css';
import './authenticator.css';
import { configureAmplify } from './configureAmplify';
import { AdminConsole } from './AdminConsole';

/**
 * Entry point of the lazily loaded admin chunk (everything that imports
 * aws-amplify lives below this module, so the public dashboard never loads
 * it). Configures Amplify from GET /config, then gates the admin panel
 * behind the Cognito Authenticator.
 *
 * Sign-up is hidden: admins are created manually in the Cognito console and
 * go through the Authenticator's forced password change on first login.
 */
export default function AdminRoot() {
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
    return <p style={styles.status}>Loading admin sign-in…</p>;
  }

  if (configState.status === 'error') {
    return (
      <section style={styles.status}>
        <p role="alert">Couldn't load the admin sign-in configuration: {configState.error}</p>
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
          <AdminConsole
            user={user}
            signOut={signOut}
            onSignedIn={() => setNotice(null)}
            onSessionExpired={setNotice}
          />
        )}
      </Authenticator>
    </div>
  );
}

const styles = {
  wrapper: { padding: '24px' },
  status: { padding: '24px' },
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
