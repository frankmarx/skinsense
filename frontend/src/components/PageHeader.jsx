import React from 'react';

/** The heading of a page: a small `eyebrow` with the section's name, the `title`, and an optional line of text. */
export function PageHeader({ eyebrow, title, children }) {
  return (
    <header className="page-header">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h2>{title}</h2>
        {children && <p className="muted">{children}</p>}
      </div>
    </header>
  );
}
