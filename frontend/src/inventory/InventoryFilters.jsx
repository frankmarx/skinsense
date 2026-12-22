import React from 'react';
import { SidebarSection } from '../components/SidebarLayout';
import { FilterTree } from '../filters/FilterTree';

/**
 * The inventory sidebar: search box and filter tree. `tree` is empty until
 * the item types are known. `filters` is useFilterSelection's result.
 */
export function InventoryFilters({ query, onQueryChange, tree, filters }) {
  const { selection, toggle, clear } = filters;
  return (
    <>
      <SidebarSection title="Search">
        <input
          type="search"
          className="input"
          placeholder="Search your items"
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
          aria-label="Search your items"
        />
      </SidebarSection>
      {tree.length > 0 && (
        <SidebarSection
          title="Filters"
          action={
            <button
              type="button"
              className="btn btn-ghost sidebar__action"
              disabled={selection.length === 0}
              onClick={clear}
            >
              Clear filters
            </button>
          }
        >
          <FilterTree nodes={tree} selection={selection} onToggle={toggle} />
        </SidebarSection>
      )}
    </>
  );
}
