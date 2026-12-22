import React from 'react';
import { SidebarLayout, SidebarSection } from '../components/SidebarLayout';

/** /views: placeholder until users can build views of skins and metrics to track. */
export function ViewsPage() {
  return (
    <main className="page page--wide">
      <SidebarLayout label="Your views" sidebar={<ViewsSidebar />}>
        <header className="page-header">
          <div>
            <span className="eyebrow">Views</span>
            <h2>Under construction</h2>
            <p className="muted">Soon you'll be able to pick skins and the metrics to track for them here.</p>
          </div>
        </header>
      </SidebarLayout>
    </main>
  );
}

/** Where the user's saved views will be listed. */
function ViewsSidebar() {
  return (
    <SidebarSection title="Your views">
      <p className="muted">No views yet.</p>
    </SidebarSection>
  );
}
