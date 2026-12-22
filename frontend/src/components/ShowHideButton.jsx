import React from 'react';

/**
 * An icon button that shows and hides part of a page, called `label`. Lit up
 * while it's `shown`. `inUse` puts a dot on it while hidden, for a part that
 * still affects the page then (filters that are on).
 */
export function ShowHideButton({ label, icon, shown, inUse = false, onToggle }) {
  const showDot = inUse && !shown;
  return (
    <button
      type="button"
      className="btn btn-secondary btn-icon"
      aria-label={label}
      aria-pressed={shown}
      title={`${shown ? 'Hide' : 'Show'} ${label.toLowerCase()}${showDot ? ' (in use)' : ''}`}
      onClick={onToggle}
    >
      {icon}
      {showDot && <span className="btn-icon__dot" />}
    </button>
  );
}
