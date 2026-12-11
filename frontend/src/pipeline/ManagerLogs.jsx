import React, { useState } from 'react';
import { LogViewer } from './LogViewer';
import { useManagerLogs } from './useManagerLogs';

const ACTIVE = new Set(['Running', 'Queued']);

/**
 * Collapsible "Logs" panel for a focused manager: its consumer Lambda's
 * CloudWatch lines, live while it runs. Open by default for a Running or
 * Queued manager; closed (and not fetched) otherwise until opened.
 * `onFinished` runs when a live manager finishes (the page refreshes).
 */
export function ManagerLogs({ node, onFinished }) {
  const [open, setOpen] = useState(ACTIVE.has(node.status));

  return (
    <section className="run-logs" aria-label="Logs">
      <div className="run-logs-header">
        <button type="button" className="run-button" onClick={() => setOpen((value) => !value)} aria-expanded={open}>
          {open ? 'Hide logs' : 'Show logs'}
        </button>
        {open && <ManagerLogsBody managerId={node.id} onFinished={onFinished} />}
      </div>
    </section>
  );
}

/** The fetched lines plus a one-line status; mounted only while open. */
function ManagerLogsBody({ managerId, onFinished }) {
  const { lines, dropped, status, error, loading } = useManagerLogs(managerId, { onFinished });
  const live = ACTIVE.has(status);

  let emptyText = 'No log lines for this run.';
  if (loading) emptyText = 'Loading logs…';
  else if (status === 'Queued') emptyText = 'Waiting for the consumer to pick this manager up…';
  else if (live) emptyText = 'Waiting for log lines…';

  return (
    <>
      <span className="run-muted run-logs-meta">
        {live && <span className="run-logs-live">● Live</span>}
        {live && ' updates every few seconds'}
        {dropped > 0 && ` · ${dropped.toLocaleString()} older lines hidden`}
      </span>
      {error && <p role="alert" className="run-error-text run-logs-error">Couldn't load logs: {error}</p>}
      <LogViewer lines={lines} emptyText={emptyText} label="Manager logs" />
    </>
  );
}
