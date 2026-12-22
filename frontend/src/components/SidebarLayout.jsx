import React from 'react';

/**
 * A page body with a sidebar on the left. The sidebar stays in view while the
 * page scrolls; on narrow screens it sits above the content instead. `label`
 * names the sidebar for screen readers.
 */
export function SidebarLayout({ label, sidebar, children }) {
  return (
    <div className="sidebar-layout">
      <aside className="sidebar" aria-label={label}>{sidebar}</aside>
      <div className="sidebar-layout__content">{children}</div>
    </div>
  );
}

/** A titled group inside a sidebar, with an optional `action` button beside the title. */
export function SidebarSection({ title, action, children }) {
  return (
    <section>
      <header className="sidebar__header">
        <h3 className="sidebar__title">{title}</h3>
        {action}
      </header>
      {children}
    </section>
  );
}
