import React from 'react';
import { PageHeader } from '../components/PageHeader';
import { SidebarLayout, SidebarSection } from '../components/SidebarLayout';

/** /views: placeholder until users can build views of skins and metrics to track. */
export function ViewsPage() {
  return (
    <main className="page page--wide">
      <SidebarLayout
        label="Your views"
        sidebar={<ViewsSidebar />}
        header={
          <PageHeader eyebrow="Views" title="Under construction">
            Soon you'll be able to pick skins and the metrics to track for them here.
          </PageHeader>
        }
      />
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
