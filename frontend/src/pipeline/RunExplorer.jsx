import React from 'react';
import { RunCanvas } from './RunCanvas';
import { RunTreeSidebar } from './RunTreeSidebar';
import { pathTo } from './runModel';

/**
 * Sidebar tree + canvas for one event, focused on `node`. Both always show
 * the same focus. Back goes up one level; from an event it leaves to the list.
 */
export function RunExplorer({ node, onSelect, onExit, onRefresh }) {
  const path = pathTo(node);
  const back = () => (node.parent ? onSelect(node.parent) : onExit());

  return (
    <div className="run-explorer">
      <div className="run-toolbar">
        <button type="button" className="run-button" onClick={back}>
          ← Back
        </button>
        <ol className="run-breadcrumb" aria-label="Breadcrumb">
          <li>
            <button type="button" className="run-link" onClick={onExit}>All runs</button>
          </li>
          {path.map((item) => (
            <li key={item.key}>
              {item === node ? (
                <span aria-current="page">{item.name}</span>
              ) : (
                <button type="button" className="run-link" onClick={() => onSelect(item)}>
                  {item.name}
                </button>
              )}
            </li>
          ))}
        </ol>
        <button type="button" className="run-button run-toolbar-end" onClick={onRefresh}>
          Refresh
        </button>
      </div>
      <div className="run-explorer-body">
        {/* Keyed by event, so hand-opened folders reset when switching events. */}
        <RunTreeSidebar key={path[0].key} root={path[0]} focus={node} path={path} onSelect={onSelect} />
        <RunCanvas node={node} onSelect={onSelect} onRefresh={onRefresh} />
      </div>
    </div>
  );
}
