import React from 'react';

/**
 * The heading of a page: a small `eyebrow` with the section's name, the
 * `title`, an optional line of text, and an optional `action` (buttons) on the right.
 */
export function PageHeader({ eyebrow, title, action, children }) {
  return (
    <header className="page-header">
      <div className="page-header__text">
        <span className="eyebrow">{eyebrow}</span>
        <h2>{title}</h2>
        {children && <p className="muted">{children}</p>}
      </div>
      {action && <div className="page-header__action">{action}</div>}
    </header>
  );
}
