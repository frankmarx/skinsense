import React, { useState } from 'react';
import { StatusBadge } from './StatusBadge';
import { LEVELS } from './runModel';

/**
 * Folder-style tree of one event. Folders on the focused path are open; any
 * folder can be opened or closed by hand. Clicking a name focuses that node.
 */
export function RunTreeSidebar({ root, focus, path, onSelect }) {
  // Hand toggles, keyed by node key; anything not toggled is open only if it
  // is on the focused path.
  const [toggled, setToggled] = useState({});
  const pathKeys = new Set(path.map((node) => node.key));
  const isOpen = (node) => toggled[node.key] ?? pathKeys.has(node.key);
  const toggle = (node) => setToggled((prev) => ({ ...prev, [node.key]: !isOpen(node) }));

  return (
    <nav className="run-sidebar" aria-label="Run tree">
      <ul role="tree" className="run-tree">
        <RunTreeItem node={root} focus={focus} isOpen={isOpen} toggle={toggle} onSelect={onSelect} />
      </ul>
    </nav>
  );
}

function RunTreeItem({ node, focus, isOpen, toggle, onSelect }) {
  const hasChildren = node.children.length > 0;
  const open = hasChildren && isOpen(node);
  const depth = LEVELS[node.level].depth;

  return (
    <li role="treeitem" aria-expanded={hasChildren ? open : undefined} aria-selected={node === focus}>
      <div className={`run-tree-row${node === focus ? ' run-tree-row--focused' : ''}`} style={{ paddingLeft: `${depth * 14 + 4}px` }}>
        {hasChildren ? (
          <button
            type="button"
            className="run-tree-toggle"
            onClick={() => toggle(node)}
            aria-label={`${open ? 'Collapse' : 'Expand'} ${node.name}`}
          >
            {open ? '▾' : '▸'}
          </button>
        ) : (
          <span className="run-tree-toggle" aria-hidden="true" />
        )}
        <button type="button" className="run-tree-name" onClick={() => onSelect(node)} title={node.name}>
          <StatusBadge status={node.status} compact />
          <span>{node.name}</span>
        </button>
      </div>
      {open && (
        <ul role="group" className="run-tree">
          {node.children.map((child) => (
            <RunTreeItem key={child.key} node={child} focus={focus} isOpen={isOpen} toggle={toggle} onSelect={onSelect} />
          ))}
        </ul>
      )}
    </li>
  );
}
