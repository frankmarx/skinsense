import React from 'react';

/** An icon button that shows and hides part of a page, called `label`. Lit up while it's `shown`. */
export function ShowHideButton({ label, icon, shown, onToggle }) {
  return (
    <button
      type="button"
      className="btn btn-secondary btn-icon"
      aria-label={label}
      aria-pressed={shown}
      title={`${shown ? 'Hide' : 'Show'} ${label.toLowerCase()}`}
      onClick={onToggle}
    >
      {icon}
    </button>
  );
}
