import React from 'react';

/**
 * A page body with a sidebar on the left. The sidebar stays in view while the
 * page scrolls; on narrow screens it sits between the page's `header` and the
 * content instead. `label` names the sidebar for screen readers. With
 * `sidebarShown` false it's hidden but keeps its state (useSidebarShown.js).
 */
export function SidebarLayout({ label, header, sidebar, sidebarShown = true, children }) {
  return (
    <div className={`sidebar-layout${sidebarShown ? '' : ' sidebar-layout--collapsed'}`}>
      <div className="sidebar-layout__header">{header}</div>
      <aside className="sidebar" aria-label={label} hidden={!sidebarShown}>{sidebar}</aside>
      <div className="sidebar-layout__content">{children}</div>
    </div>
  );
}

/** A titled group inside a sidebar, with an optional `action` button beside the title. */
export function SidebarSection({ title, action, children }) {
  return (
    <section>
      <header className="sidebar__header">
        <h3 className="group-label">{title}</h3>
        {action}
      </header>
      {children}
    </section>
  );
}
