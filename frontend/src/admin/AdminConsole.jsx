import React, { useCallback, useEffect, useRef, useState } from 'react';
import { fetchAuthSession } from 'aws-amplify/auth';
import { adminFetch } from '../api/adminFetch';
import { AdminPanel } from '../pages/AdminPage';

const EVENT_LIST = [
  { name: 'Sync Item Listings', event_type: 'etl_csfloat_item_listings' },
  { name: 'Test CSFloat Connection', event_type: 'etl_csfloat_test_connection' },
];

/**
 * Signed-in admin view: loads logs, triggers events, and maps API errors to
 * UI states.
 *   401 → sign out, back to the login form with a short notice.
 *   403 → "not in the admin group" view with a sign-out button; no retries.
 *   other → the backend's `message`, shown inline.
 */
export function AdminConsole({ user, signOut, onSignedIn, onSessionExpired }) {
  const [logs, setLogs] = useState([]);
  const [logsError, setLogsError] = useState(null);
  const [actionMessage, setActionMessage] = useState(null);
  const [forbidden, setForbidden] = useState(false);
  const [email, setEmail] = useState(null);
  const signingOut = useRef(false);

  useEffect(() => {
    onSignedIn();
    fetchAuthSession()
      .then((session) => setEmail(session.tokens?.idToken?.payload?.email ?? null))
      .catch(() => {});
    // Run once per sign-in.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The Authenticator hands down a new signOut on re-render; keep the latest
  // callbacks in a ref so fetchLogs stays stable and the initial load runs
  // once (re-running it on every render would repeat a 403).
  const callbacks = useRef({ signOut, onSessionExpired });
  callbacks.current = { signOut, onSessionExpired };

  // Returns true when the error was handled as an auth failure (401/403).
  const handleAuthError = useCallback((err) => {
    if (err.status === 401) {
      if (!signingOut.current) {
        signingOut.current = true;
        callbacks.current.onSessionExpired('Your session has expired. Please sign in again.');
        callbacks.current.signOut();
      }
      return true;
    }
    if (err.status === 403) {
      setForbidden(true);
      return true;
    }
    return false;
  }, []);

  const fetchLogs = useCallback(async () => {
    try {
      const data = await adminFetch('/logs');
      setLogs(data?.logs ?? []);
      setLogsError(null);
    } catch (err) {
      if (!handleAuthError(err)) setLogsError(err.message);
    }
  }, [handleAuthError]);

  useEffect(() => {
    fetchLogs();
  }, [fetchLogs]);

  const triggerEvent = async (eventType) => {
    if (!window.confirm(`Trigger ${eventType}?`)) return;
    setActionMessage(null);
    try {
      const data = await adminFetch('/events/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event_type: eventType }),
      });
      setActionMessage({ type: 'success', text: data?.status ?? `Queued ${eventType}` });
      fetchLogs();
    } catch (err) {
      if (!handleAuthError(err)) setActionMessage({ type: 'error', text: err.message });
    }
  };

  const displayName = email || user?.signInDetails?.loginId || user?.username;

  if (forbidden) {
    return (
      <section style={styles.forbidden}>
        <h2>Admin Panel</h2>
        <p role="alert" style={{ margin: '12px 0' }}>
          Your account isn't in the admin group.
          {displayName ? ` (signed in as ${displayName})` : ''}
        </p>
        <button onClick={signOut} style={styles.button}>
          Sign out
        </button>
      </section>
    );
  }

  return (
    <AdminPanel
      eventList={EVENT_LIST}
      triggerEvent={triggerEvent}
      logs={logs}
      logsError={logsError}
      actionMessage={actionMessage}
      userLabel={displayName}
      signOut={signOut}
    />
  );
}

const styles = {
  forbidden: { maxWidth: '480px' },
  button: {
    padding: '6px 12px',
    border: '1px solid var(--border-color)',
    borderRadius: '6px',
    background: 'var(--bg-secondary)',
    color: 'var(--text-primary)',
    cursor: 'pointer',
  },
};
