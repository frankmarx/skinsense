import React from 'react';

// Boxes laid out like the breakdown's tiles.
const TreemapIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="3" y="3" width="18" height="18" rx="2" />
    <path d="M12 3v18M12 11h9M16.5 11v10" />
  </svg>
);

/** The icon button that shows and hides the breakdown; lit up while it's `shown`. */
export function BreakdownToggle({ shown, onToggle }) {
  return (
    <button
      type="button"
      className="btn btn-secondary btn-icon"
      aria-label="Breakdown"
      aria-pressed={shown}
      title={shown ? 'Hide breakdown' : 'Show breakdown'}
      onClick={onToggle}
    >
      <TreemapIcon />
    </button>
  );
}
