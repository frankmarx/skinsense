import React, { useCallback, useEffect, useRef, useState } from 'react';
import { authFetch } from '../api/authFetch';
import { AdminPanel } from '../pages/AdminPage';

// Manual runs. Each body names exactly one schedule, manager or job; see
// SCHEDULES / MANAGERS / JOB_DEFINITIONS in
// backend/chalicelib/orchestration/definitions.py.
const RUN_ACTIONS = [
  { label: 'Run once_daily (all managers)', body: { schedule: 'once_daily' } },
  { label: 'Load market.csgo', body: { manager: 'load_market_csgo' } },
  { label: 'Load Skinport', body: { manager: 'load_skinport' } },
  { label: 'Load CSFloat', body: { manager: 'load_csfloat' } },
  { label: 'Test CSFloat connection', body: { job: 'csfloat_test_connection' } },
  { label: 'Test market.csgo connection', body: { job: 'market_csgo_test_connection' } },
];

/**
 * Admin view (shown only to `admin` group members; the backend checks the
 * group too): loads run logs, dispatches manual runs, and maps API errors
 * to UI states.
 *   401 → sign out, back to the login form with a short notice.
 *   403 → "not in the admin group" view with a sign-out button; no retries.
 *   other → the backend's `message`, shown inline.
 */
export function AdminConsole({ signOut, sessionExpired, userLabel }) {
  const [events, setEvents] = useState([]);
  const [logsError, setLogsError] = useState(null);
  const [actionMessage, setActionMessage] = useState(null);
  const [forbidden, setForbidden] = useState(false);

  // The Authenticator hands down new callbacks on re-render; keep the latest
  // in a ref so fetchLogs stays stable and the initial load runs once
  // (re-running it on every render would repeat a 403).
  const callbacks = useRef({ sessionExpired });
  callbacks.current = { sessionExpired };

  // Returns true when the error was handled as an auth failure (401/403).
  const handleAuthError = useCallback((err) => {
    if (err.status === 401) {
      callbacks.current.sessionExpired();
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
      const data = await authFetch('/logs');
      setEvents(data?.events ?? []);
      setLogsError(null);
    } catch (err) {
      if (!handleAuthError(err)) setLogsError(err.message);
    }
  }, [handleAuthError]);

  useEffect(() => {
    fetchLogs();
  }, [fetchLogs]);

  const runAction = async (action) => {
    if (!window.confirm(`${action.label}?`)) return;
    setActionMessage(null);
    try {
      const data = await authFetch('/events/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(action.body),
      });
      setActionMessage({ type: 'success', text: data?.status ?? `Queued: ${action.label}` });
      fetchLogs();
    } catch (err) {
      if (!handleAuthError(err)) setActionMessage({ type: 'error', text: err.message });
    }
  };

  if (forbidden) {
    return (
      <section style={styles.forbidden}>
        <h2>Admin Panel</h2>
        <p role="alert" style={{ margin: '12px 0' }}>
          Your account isn't in the admin group.
          {userLabel ? ` (signed in as ${userLabel})` : ''}
        </p>
        <button onClick={signOut} style={styles.button}>
          Sign out
        </button>
      </section>
    );
  }

  return (
    <AdminPanel
      actions={RUN_ACTIONS}
      runAction={runAction}
      events={events}
      refreshLogs={fetchLogs}
      logsError={logsError}
      actionMessage={actionMessage}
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
