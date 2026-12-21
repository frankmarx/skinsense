import React from 'react';
import { NavLink, Outlet, useOutletContext } from 'react-router-dom';
import { PipelineHealthPage } from '../pipeline/PipelineHealthPage';


const formatTime = (value) => (value ? new Date(value).toLocaleString() : '—');

const formatDuration = (start, end) => {
  if (!start || !end) return '';
  const seconds = Math.round((new Date(end) - new Date(start)) / 1000);
  return seconds >= 60 ? `${Math.floor(seconds / 60)}m ${seconds % 60}s` : `${seconds}s`;
};

const Status = ({ value }) => (
  <span className={`status-text status-text--${String(value).toLowerCase()}`}>{value}</span>
);

const Note = ({ text }) => (text ? <div className="run-row-note">{text}</div> : null);

// One run level as a collapsible row: name, status, duration, then children.
const RunRow = ({ title, status, start, end, error, open, children }) => (
  <details open={open} className="run-row-details">
    <summary className="run-row-summary">
      <span>{title}</span>
      <Status value={status} />
      <span className="muted">{formatTime(start)}</span>
      <span className="muted">{formatDuration(start, end)}</span>
    </summary>
    <Note text={error} />
    <div className="run-row-children">{children}</div>
  </details>
);

const Operations = ({ operations }) => (
  <table className="ops-table">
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
          <td className="muted">{op.error_message ?? ''}</td>
        </tr>
      ))}
    </tbody>
  </table>
);

const ADMIN_TABS = [
  { to: '/admin/actions', label: 'Actions' },
  { to: '/admin/health', label: 'Pipeline health' },
];

/**
 * Control Center layout: the header and tabs, then the page for the current
 * URL (/admin/actions or /admin/health). Each tab is a link, so a page
 * survives a refresh and can be bookmarked. The admin data comes from
 * AdminConsole and reaches the pages through the outlet context.
 */
export const AdminPanel = (props) => (
  <main className="page">
    <header className="page-header">
      <div>
        <span className="eyebrow">Admin</span>
        <h2>Control Center</h2>
      </div>
    </header>
    <nav className="tabs" aria-label="Control Center pages">
      {ADMIN_TABS.map((tab) => (
        <NavLink key={tab.to} to={tab.to} className="tab">
          {tab.label}
        </NavLink>
      ))}
    </nav>
    <Outlet context={props} />
  </main>
);

/** /admin/health: the pipeline health view of the run logs. */
export const AdminHealthView = () => {
  const { events, logsError, refreshLogs } = useOutletContext();
  return <PipelineHealthPage events={events} error={logsError} onRefresh={refreshLogs} />;
};

/**
 * /admin/actions: manual run buttons and the run log, nested
 * event → manager → job → operation (stage). An event's status comes from
 * its managers (derived by GET /logs).
 */
export const AdminActionsView = () => {
  const { actions, runAction, events, refreshLogs, logsError, actionMessage } = useOutletContext();
  return (
  <>
    <div className="panel">
      <div className="panel-title"><h3>Run now</h3></div>
      <div className="action-row">
        {actions.map((action, index) => (
          <button
            key={action.label}
            type="button"
            onClick={() => runAction(action)}
            className={`btn btn-sm ${index === 0 ? 'btn-primary' : 'btn-secondary'}`}
          >
            {action.label}
          </button>
        ))}
      </div>
      {actionMessage && (
        <p
          role={actionMessage.type === 'error' ? 'alert' : 'status'}
          className={actionMessage.type === 'error' ? 'error-text' : 'muted'}
          style={{ marginTop: '12px' }}
        >
          {actionMessage.text}
        </p>
      )}
    </div>
    <div className="panel">
    <div className="panel-title">
      <h3>Runs</h3>
      <button type="button" onClick={refreshLogs} className="btn btn-secondary btn-sm">Refresh</button>
    </div>
    {logsError ? (
      <p role="alert" className="error-text">Couldn't load logs: {logsError}</p>
    ) : events.length === 0 ? (
      <p className="muted">No runs yet.</p>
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
    </div>
  </>
  );
};
