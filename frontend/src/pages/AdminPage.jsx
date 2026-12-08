import React from 'react';

export const AdminPanel = ({
  eventList,
  triggerEvent,
  logs,
  logsError,
  actionMessage,
  userLabel,
  signOut,
}) => (
  <section>
    <div style={styles.titleRow}>
      <h2>Admin Panel</h2>
      <div style={styles.account}>
        {userLabel && <span style={styles.user}>Signed in as {userLabel}</span>}
        <button onClick={signOut} style={styles.button}>Sign out</button>
      </div>
    </div>
    <div style={{ margin: '20px 0' }}>
      <h3>Available Events</h3>
      {eventList.map(event => (
        <button key={event.event_type} onClick={() => triggerEvent(event.event_type)} style={{ marginRight: '10px' }}>
          {event.name}
        </button>
      ))}
      {actionMessage && (
        <p
          role={actionMessage.type === 'error' ? 'alert' : 'status'}
          style={{ marginTop: '8px', color: actionMessage.type === 'error' ? '#dc2626' : 'var(--text-secondary)' }}
        >
          {actionMessage.text}
        </p>
      )}
    </div>
    <h3>Logs</h3>
    {logsError ? (
      <p role="alert" style={{ color: '#dc2626' }}>Couldn't load logs: {logsError}</p>
    ) : (
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead>
          <tr><th>Action</th><th>Status</th><th>Time</th></tr>
        </thead>
        <tbody>
          {logs.map(log => (
            <tr key={log.id}>
              <td>{log.action}</td>
              <td>{log.status}</td>
              <td>{new Date(log.start_time).toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
    )}
  </section>
);

const styles = {
  titleRow: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' },
  account: { display: 'flex', alignItems: 'center', gap: '12px' },
  user: { color: 'var(--text-secondary)', fontSize: '14px' },
  button: { padding: '6px 12px', border: '1px solid var(--border-color)', borderRadius: '6px', background: 'var(--bg-secondary)', color: 'var(--text-primary)', cursor: 'pointer' },
};
