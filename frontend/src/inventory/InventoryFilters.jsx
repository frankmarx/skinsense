import React from 'react';
import { SidebarSection } from '../components/SidebarLayout';

/**
 * The inventory sidebar: search box and item type list. `typeCounts` is
 * countByType's result (inventoryModel.js), empty until the types are known.
 * `selectedType` is a type or null for all; `onSelectType` gets the new one.
 */
export function InventoryFilters({ query, onQueryChange, typeCounts, selectedType, onSelectType }) {
  const total = typeCounts.reduce((sum, entry) => sum + entry.count, 0);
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
      {typeCounts.length > 0 && (
        <SidebarSection title="Item type">
          <div className="sidebar__list">
            <TypeButton
              label="All types"
              count={total}
              selected={!selectedType}
              onClick={() => onSelectType(null)}
            />
            {typeCounts.map(({ type, count }) => (
              <TypeButton
                key={type}
                label={type}
                count={count}
                selected={type === selectedType}
                onClick={() => onSelectType(type)}
              />
            ))}
          </div>
        </SidebarSection>
      )}
    </>
  );
}

function TypeButton({ label, count, selected, onClick }) {
  return (
    <button type="button" className="sidebar__item" aria-pressed={selected} onClick={onClick}>
      <span>{label}</span>
      <span className="sidebar__count">{count}</span>
    </button>
  );
}
