import React, { useState } from 'react';
import { PipelineHealthPage } from '../pipeline/PipelineHealthPage';

const STATUS_COLORS = {
  Completed: '#16a34a',
  Failed: '#dc2626',
  Skipped: 'var(--text-secondary)',
  Running: '#2563eb',
  Queued: 'var(--text-secondary)',
};

const formatTime = (value) => (value ? new Date(value).toLocaleString() : '—');

const formatDuration = (start, end) => {
  if (!start || !end) return '';
  const seconds = Math.round((new Date(end) - new Date(start)) / 1000);
  return seconds >= 60 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s` : `${seconds}s`;
};

const Status = ({ value }) => (
  <span style={{ color: STATUS_COLORS[value] ?? 'var(--text-primary)', fontWeight: 600 }}>{value}</span>
);

const Note = ({ text }) => (text ? <div style={styles.note}>{text}</div> : null);

// One run level as a collapsible row: name, status, duration, then children.
const RunRow = ({ title, status, start, end, error, open, children }) => (
  <details open={open} style={styles.details}>
    <summary style={styles.summary}>
      <span>{title}</span>
      <Status value={status} />
      <span style={styles.muted}>{formatTime(start)}</span>
      <span style={styles.muted}>{formatDuration(start, end)}</span>
    </summary>
    <Note text={error} />
    <div style={styles.children}>{children}</div>
  </details>
);

const Operations = ({ operations }) => (
  <table style={styles.table}>
    <thead>
      <tr><th>Stage</th><th>Status</th><th>Records</th><th>Duration</th><th>Note</th></tr>
    </thead>
    <tbody>
      {operations.map((op) => (
        <tr key={op.op_id}>
          <td>{op.stage}</td>
          <td><Status value={op.status} /></td>
          <td>{op.record_count ?? '—'}</td>
          <td>{formatDuration(op.start_time, op.end_time)}</td>
          <td style={styles.muted}>{op.error_message ?? ''}</td>
        </tr>
      ))}
    </tbody>
  </table>
);

/**
 * Admin panel: manual run buttons and the run log, nested
 * event → manager → job → operation (stage). An event's status comes from
 * its managers (derived by GET /logs).
 */
export const AdminPanel = ({
  actions,
  runAction,
  events,
  refreshLogs,
  logsError,
  actionMessage,
}) => {
  const [tab, setTab] = useState('runs');
  return (
  <section>
    <h2>Admin Panel</h2>
    <div role="tablist" style={styles.tabs}>
      {[['runs', 'Runs'], ['health', 'Pipeline health']].map(([key, label]) => (
        <button
          key={key}
          role="tab"
          aria-selected={tab === key}
          onClick={() => setTab(key)}
          style={{ ...styles.tab, ...(tab === key ? styles.tabActive : {}) }}
        >
          {label}
        </button>
      ))}
    </div>
    {tab === 'health' ? (
      <PipelineHealthPage events={events} error={logsError} onRefresh={refreshLogs} />
    ) : (
    <>
    <div style={{ margin: '20px 0' }}>
      <h3>Run now</h3>
      <div style={styles.actions}>
        {actions.map((action) => (
          <button key={action.label} onClick={() => runAction(action)} style={styles.button}>
            {action.label}
          </button>
        ))}
      </div>
      {actionMessage && (
        <p
          role={actionMessage.type === 'error' ? 'alert' : 'status'}
          style={{ marginTop: '8px', color: actionMessage.type === 'error' ? '#dc2626' : 'var(--text-secondary)' }}
        >
          {actionMessage.text}
        </p>
      )}
    </div>
    <div style={styles.titleRow}>
      <h3>Runs</h3>
      <button onClick={refreshLogs} style={styles.button}>Refresh</button>
    </div>
    {logsError ? (
      <p role="alert" style={{ color: '#dc2626' }}>Couldn't load logs: {logsError}</p>
    ) : events.length === 0 ? (
      <p style={styles.muted}>No runs yet.</p>
    ) : (
      events.map((event) => (
        <RunRow
          key={event.event_id}
          title={`${event.event_name} (${event.source})`}
          status={event.status}
          start={event.event_time}
          end={event.end_time}
          open={event.status !== 'Completed'}
        >
          {event.managers.map((manager) => (
            <RunRow
              key={manager.manager_id}
              title={manager.manager_name}
              status={manager.status}
              start={manager.start_time}
              end={manager.end_time}
              error={manager.error_message}
              open={manager.status === 'Failed' || manager.status === 'Running'}
            >
              {manager.jobs.map((job) => (
                <RunRow
                  key={job.job_id}
                  title={job.job_name}
                  status={job.status}
                  start={job.start_time}
                  end={job.end_time}
                  error={job.error_message}
                  open={job.status === 'Failed'}
                >
                  {job.operations.length > 0 && <Operations operations={job.operations} />}
                </RunRow>
              ))}
            </RunRow>
          ))}
        </RunRow>
      ))
    )}
    </>
    )}
  </section>
  );
};

const styles = {
  tabs: { display: 'flex', gap: '4px', borderBottom: '1px solid var(--border-color)', margin: '16px 0 20px' },
  tab: { padding: '8px 14px', border: 'none', borderBottom: '2px solid transparent', background: 'none', color: 'var(--text-secondary)', cursor: 'pointer', fontSize: '14px', fontWeight: 600, marginBottom: '-1px' },
  tabActive: { color: 'var(--text-primary)', borderBottomColor: 'var(--accent-color)' },
  titleRow: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' },
  actions: { display: 'flex', flexWrap: 'wrap', gap: '10px' },
  button: { padding: '6px 12px', border: '1px solid var(--border-color)', borderRadius: '6px', background: 'var(--bg-secondary)', color: 'var(--text-primary)', cursor: 'pointer' },
  details: { borderLeft: '2px solid var(--border-color)', margin: '6px 0', paddingLeft: '10px' },
  summary: { display: 'grid', gridTemplateColumns: 'minmax(180px, 2fr) 100px minmax(150px, 1fr) 70px', gap: '12px', cursor: 'pointer', padding: '4px 0' },
  children: { marginLeft: '8px' },
  note: { color: 'var(--text-secondary)', fontSize: '13px', margin: '2px 0 6px', whiteSpace: 'pre-wrap' },
  muted: { color: 'var(--text-secondary)', fontSize: '13px' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: '13px', margin: '4px 0 8px' },
};
