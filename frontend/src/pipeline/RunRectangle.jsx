import React from 'react';
import { StatusBadge } from './StatusBadge';
import { LEVELS, formatDuration, formatTime, summarize } from './runModel';

/**
 * The one box every level is drawn with. `depth` picks its shade
 * (--run-depth-N). With `onSelect` it is a clickable child box; without it,
 * it is the large focused box, and `children` are drawn inside it.
 */
export function RunRectangle({ node, depth, onSelect, children }) {
  const large = !onSelect;
  const className = [
    'run-rect',
    large ? 'run-rect--large' : 'run-rect--small',
    node.status === 'Failed' ? 'run-rect--failed' : '',
  ].join(' ');
  const style = { background: `var(--run-depth-${depth})` };

  const header = (
    <div className="run-rect-header">
      <div className="run-rect-title">
        <span className="run-rect-level">{LEVELS[node.level].label}</span>
        <span className="run-rect-name">{node.name}</span>
      </div>
      <StatusBadge status={node.status} />
    </div>
  );

  const meta = (
    <div className="run-rect-meta">
      {large && <span>{formatTime(node.startTime)}</span>}
      {formatDuration(node.startTime, node.endTime) && <span>{formatDuration(node.startTime, node.endTime)}</span>}
      {summarize(node) && <span>{summarize(node)}</span>}
      {large && node.level === 'event' && <span>{node.details.source}</span>}
      {large && node.level === 'manager' && node.details.cloudwatchUrl && (
        <a
          className="run-rect-link"
          href={node.details.cloudwatchUrl}
          target="_blank"
          rel="noopener noreferrer"
          title={node.details.requestId ? `Lambda request ${node.details.requestId}` : undefined}
        >
          CloudWatch logs ↗
        </a>
      )}
    </div>
  );

  if (!large) {
    return (
      <button type="button" className={className} style={style} onClick={() => onSelect(node)}>
        {header}
        {meta}
        {node.errorMessage && node.status === 'Failed' && (
          <div className="run-rect-error run-rect-error--clamped">{node.errorMessage}</div>
        )}
      </button>
    );
  }

  return (
    <section className={className} style={style} aria-label={`${LEVELS[node.level].label} ${node.name}`}>
      {header}
      {meta}
      {/* An operation's message is in its details (and may be a note, not an error). */}
      {node.errorMessage && node.level !== 'operation' && <div className="run-rect-error">{node.errorMessage}</div>}
      <div className="run-rect-body">{children}</div>
    </section>
  );
}
