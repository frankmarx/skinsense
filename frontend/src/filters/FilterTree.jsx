import React, { useEffect, useRef, useState } from 'react';
import { checkState } from './filterSelection';
import './filters.css';

const ChevronIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="m9 6 6 6-6 6" />
  </svg>
);

/**
 * Checkbox tree of filters. Clicking a row opens it; its checkbox filters.
 * `nodes` comes from buildFilterTree, `selection` holds the checked IDs
 * (filterSelection.js), and `onToggle` gets the ID whose checkbox was clicked.
 */
export function FilterTree({ nodes, selection, onToggle }) {
  return (
    <ul className="filter-tree">
      {nodes.map((node) => (
        <FilterNode key={node.id} node={node} selection={selection} onToggle={onToggle} />
      ))}
    </ul>
  );
}

function FilterNode({ node, selection, onToggle }) {
  const [open, setOpen] = useState(false);
  const state = checkState(selection, node.id);
  const toggle = () => onToggle(node.id);
  const hasChildren = node.children.length > 0;

  return (
    <li>
      <div className={`filter-row filter-row--${state}`}>
        {/* A row with nothing to open works its checkbox instead. */}
        <button
          type="button"
          className="filter-row__open"
          aria-expanded={hasChildren ? open : undefined}
          onClick={hasChildren ? () => setOpen(!open) : toggle}
        >
          <span className="filter-row__chevron">{hasChildren && <ChevronIcon />}</span>
          <span className="filter-row__label">{node.label}</span>
          <span className="filter-row__count">{node.count}</span>
        </button>
        <FilterCheckbox state={state} label={node.label} onChange={toggle} />
      </div>
      {open && <FilterTree nodes={node.children} selection={selection} onToggle={onToggle} />}
    </li>
  );
}

/** A checkbox that shows a dash when only part of what's under it is checked. */
function FilterCheckbox({ state, label, onChange }) {
  const ref = useRef(null);
  // The dash can only be set from script; HTML has no attribute for it.
  useEffect(() => {
    ref.current.indeterminate = state === 'partial';
  }, [state]);

  return (
    <label className="filter-row__checkbox">
      <input
        ref={ref}
        type="checkbox"
        checked={state === 'checked'}
        onChange={onChange}
        aria-label={`Filter by ${label}`}
      />
    </label>
  );
}
