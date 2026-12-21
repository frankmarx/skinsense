import React, { useMemo, useState } from 'react';
import { LogViewer } from './LogViewer';
import { useManagerLogs } from './useManagerLogs';

const ACTIVE = new Set(['Running', 'Queued']);

/** Log lines carry the first 8 characters of their op (or job) ID. */
const SHORT_ID_LENGTH = 8;
const stamp = (level, id) => `[${level}=${String(id).slice(0, SHORT_ID_LENGTH)}]`;

/** The manager a node runs under (logs are read per manager invocation). */
function managerOf(node) {
  let current = node;
  while (current && current.level !== 'manager') current = current.parent;
  return current;
}

/**
 * The stamps whose lines belong to a node: none for a manager (every
 * line), the job's own stamp plus its operations' for a job, the
 * operation's for an operation. See backend utils/log_context.py.
 */
function stampsFor(node) {
  if (node.level === 'operation') return [stamp('op', node.id)];
  if (node.level === 'job') return [stamp('job', node.id), ...node.children.map((op) => stamp('op', op.id))];
  return null;
}

/**
 * Collapsible "Logs" panel for a focused manager, job or operation: the
 * manager's consumer Lambda CloudWatch lines, live while it runs, narrowed
 * to the job's or operation's stamped lines. Open by default while the
 * node is Running or Queued; closed (and not fetched) otherwise until
 * opened. `onFinished` runs when a live manager finishes (the page
 * refreshes).
 */
export function RunLogs({ node, onFinished }) {
  const [open, setOpen] = useState(ACTIVE.has(node.status));
  const manager = managerOf(node);
  if (!manager) return null;

  return (
    <section className="run-logs" aria-label="Logs">
      <div className="run-logs-header">
        <button type="button" className="run-button" onClick={() => setOpen((value) => !value)} aria-expanded={open}>
          {open ? 'Hide logs' : 'Show logs'}
        </button>
        {open && <RunLogsBody managerId={manager.id} node={node} onFinished={onFinished} />}
      </div>
    </section>
  );
}

/** The fetched lines plus a one-line status; mounted only while open. */
function RunLogsBody({ managerId, node, onFinished }) {
  const { lines, dropped, status, error, loading } = useManagerLogs(managerId, { onFinished });
  const live = ACTIVE.has(status);
  const stamps = stampsFor(node);
  // A string key, so a re-rendered node with the same operations doesn't refilter.
  const stampKey = stamps ? stamps.join(' ') : '';
  const shown = useMemo(() => {
    if (!stampKey) return lines;
    const wanted = stampKey.split(' ');
    return lines.filter((line) => wanted.some((s) => line.message.includes(s)));
  }, [lines, stampKey]);

  let emptyText = `No log lines for this ${node.level}.`;
  if (loading) emptyText = 'Loading logs…';
  else if (status === 'Queued') emptyText = 'Waiting for the consumer to pick this manager up…';
  else if (live) emptyText = 'Waiting for log lines…';
  else if (stamps && lines.length > 0) {
    emptyText = `No lines stamped for this ${node.level}. Runs logged before line stamping only show on the manager.`;
  }

  return (
    <>
      <span className="run-muted run-logs-meta">
        {live && <span className="run-logs-live">Live</span>}
        {live && ' updates every few seconds'}
        {dropped > 0 && ` · ${dropped.toLocaleString()} older lines hidden`}
      </span>
      {error && <p role="alert" className="run-error-text run-logs-error">Couldn't load logs: {error}</p>}
      <LogViewer lines={shown} emptyText={emptyText} label={`${node.level} logs`} />
    </>
  );
}
