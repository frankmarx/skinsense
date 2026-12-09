import React from 'react';
import { StatusBadge } from './StatusBadge';
import { LEVELS, LEVEL_ORDER, formatDuration, formatTime, pathTo, summarize } from './runModel';

/** Every run of the chosen level, newest first. Clicking a row opens it. */
export function RunList({ level, onLevelChange, nodes, onSelect, onRefresh }) {
  const showParents = level !== 'event';

  return (
    <div>
      <div className="run-toolbar">
        <label className="run-level-picker">
          Show
          <select value={level} onChange={(e) => onLevelChange(e.target.value)}>
            {LEVEL_ORDER.map((key) => (
              <option key={key} value={key}>{LEVELS[key].plural}</option>
            ))}
          </select>
        </label>
        <span className="run-muted">{nodes.length} {LEVELS[level].plural.toLowerCase()}</span>
        <button type="button" className="run-button run-toolbar-end" onClick={onRefresh}>
          Refresh
        </button>
      </div>
      {nodes.length === 0 ? (
        <p className="run-muted">No {LEVELS[level].plural.toLowerCase()} yet.</p>
      ) : (
        <table className="run-table">
          <thead>
            <tr>
              <th>Name</th>
              {showParents && <th>Part of</th>}
              <th>Status</th>
              <th>Started</th>
              <th>Duration</th>
              <th>{level === 'operation' ? 'Records' : 'Contains'}</th>
            </tr>
          </thead>
          <tbody>
            {nodes.map((node) => (
              <tr key={node.key} className={node.status === 'Failed' ? 'run-row--failed' : ''}>
                <td>
                  <button type="button" className="run-link" onClick={() => onSelect(node)}>
                    {node.name}
                  </button>
                  {node.level === 'event' && <span className="run-muted"> · {node.details.source}</span>}
                </td>
                {showParents && (
                  <td className="run-muted">
                    {pathTo(node).slice(0, -1).map((item) => item.name).join(' › ')}
                  </td>
                )}
                <td><StatusBadge status={node.status} /></td>
                <td className="run-muted">{formatTime(node.startTime)}</td>
                <td className="run-muted">{formatDuration(node.startTime, node.endTime)}</td>
                <td className="run-muted">{summarize(node)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
