import React from 'react';
import { RunLogs } from './RunLogs';
import { RunRectangle } from './RunRectangle';
import { LEVELS, formatDuration, formatTime } from './runModel';

/**
 * The focused node as a large rectangle with its children inside, one shade
 * darker per level: canvas = depth d-1 (white for an event), focused box =
 * depth d, children = depth d+1. An operation has no children, so its box
 * shows its details instead. Managers, jobs and operations also get a
 * logs panel (live while running); `onRefresh` reloads the page's runs
 * when a live manager finishes.
 */
export function RunCanvas({ node, onSelect, onRefresh }) {
  const depth = LEVELS[node.level].depth;
  const childLevel = LEVELS[node.level].child;

  return (
    <div className="run-canvas" style={{ background: depth === 0 ? 'var(--run-depth-bg)' : `var(--run-depth-${depth - 1})` }}>
      <RunRectangle node={node} depth={depth}>
        {node.level === 'operation' ? (
          <OperationDetails node={node} />
        ) : node.children.length === 0 ? (
          <p className="run-empty">No {LEVELS[childLevel].plural.toLowerCase()} recorded.</p>
        ) : (
          <div className="run-grid">
            {node.children.map((child) => (
              <RunRectangle key={child.key} node={child} depth={depth + 1} onSelect={onSelect} />
            ))}
          </div>
        )}
        {node.level === 'job' && <JobContext node={node} />}
        {/* Keyed so switching nodes resets the panel and its polling. */}
        {node.level !== 'event' && <RunLogs key={node.key} node={node} onFinished={onRefresh} />}
      </RunRectangle>
    </div>
  );
}

function JobContext({ node }) {
  const { datasourceId, params } = node.details;
  const hasParams = params && Object.keys(params).length > 0;
  if (datasourceId == null && !hasParams) return null;
  return (
    <dl className="run-details run-details--footer">
      {datasourceId != null && <Detail label="Datasource">{datasourceId}</Detail>}
      {hasParams && <Detail label="Params"><pre>{JSON.stringify(params, null, 2)}</pre></Detail>}
    </dl>
  );
}

/** Everything known about one operation, including its job's context. */
function OperationDetails({ node }) {
  const job = node.parent;
  const manager = job?.parent;
  const event = manager?.parent;
  const { params, datasourceId } = job?.details ?? {};

  return (
    <dl className="run-details">
      <Detail label="Action">{node.details.action}</Detail>
      <Detail label="Records">{node.details.recordCount?.toLocaleString() ?? '—'}</Detail>
      <Detail label="Started">{formatTime(node.startTime)}</Detail>
      <Detail label="Ended">{formatTime(node.endTime)}</Detail>
      <Detail label="Duration">{formatDuration(node.startTime, node.endTime) || '—'}</Detail>
      <Detail label={node.status === 'Failed' ? 'Error' : 'Note'}>{node.errorMessage ?? '—'}</Detail>
      <Detail label="Job">{job?.name}</Detail>
      <Detail label="Manager">{manager?.name}</Detail>
      <Detail label="Event">{event ? `${event.name} (${event.details.source})` : '—'}</Detail>
      <Detail label="Datasource">{datasourceId ?? '—'}</Detail>
      <Detail label="Params">
        {params && Object.keys(params).length > 0 ? <pre>{JSON.stringify(params, null, 2)}</pre> : '—'}
      </Detail>
      <Detail label="Operation ID"><code>{node.id}</code></Detail>
    </dl>
  );
}

function Detail({ label, children }) {
  return (
    <div className="run-detail">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
