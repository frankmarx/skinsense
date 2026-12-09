import React from 'react';

const KNOWN = new Set(['Completed', 'Running', 'Queued', 'Failed', 'Skipped']);

/** Run status as a pill. `compact` shows only the colored dot (with a tooltip). */
export function StatusBadge({ status, compact = false }) {
  const tone = KNOWN.has(status) ? status.toLowerCase() : 'unknown';
  if (compact) {
    return <span className={`run-status-dot run-status--${tone}`} title={status} aria-label={status} />;
  }
  return (
    <span className={`run-status run-status--${tone}`}>
      <span className="run-status-dot" aria-hidden="true" />
      {status}
    </span>
  );
}
