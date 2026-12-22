import React, { useMemo, useState } from 'react';
import { CenteredSpinner } from '../components/Spinner';
import { PageHeader } from '../components/PageHeader';
import { ShowHideButton } from '../components/ShowHideButton';
import { SidebarLayout } from '../components/SidebarLayout';
import { useSidebarShown } from '../components/useSidebarShown';
import { matchesSelection } from '../filters/filterSelection';
import { buildFilterTree, pathId } from '../filters/filterTreeModel';
import { useFilterSelection } from '../filters/useFilterSelection';
import { breakdownTiles, breakdownTitle, valueItems } from './breakdownModel';
import { FilterIcon, TreemapIcon } from './icons';
import { InventoryBreakdown } from './InventoryBreakdown';
import { InventoryFilters } from './InventoryFilters';
import { InventoryCard } from './InventoryCard';
import { searchInventory } from './inventoryModel';
import { useBreakdownSetting } from './useBreakdownSetting';
import { useInventoryData } from './useInventoryData';
import './inventory.css';

/**
 * /inventory: the signed-in user's items as a grid of cards, with a breakdown
 * of their value and the filters in a sidebar. The filter tree and the
 * breakdown share one selection (useFilterSelection), so either can change it.
 */
export function InventoryPage() {
  const { loading, inventory, rows, prices, errors } = useInventoryData();
  const [query, setQuery] = useState('');
  const [filtersShown, setFiltersShown] = useSidebarShown();
  const breakdown = useBreakdownSetting();

  const tree = useMemo(
    () => buildFilterTree(rows.map(({ path, amount }) => ({ path, count: amount }))),
    [rows],
  );
  const filters = useFilterSelection(tree);
  const tiles = useMemo(
    () => breakdownTiles(valueItems(rows, prices?.items ?? []), filters.selection),
    [rows, prices, filters.selection],
  );
  const visible = searchInventory(
    rows.filter((row) => matchesSelection(filters.selection, pathId(row.path))),
    query,
  );
  const totalItems = rows.reduce((sum, row) => sum + row.amount, 0);

  // Without prices there is nothing to break down.
  const hasBreakdown = rows.length > 0 && Boolean(prices);

  if (loading || breakdown.loading) return <InventoryLoading filtersShown={filtersShown} />;

  return (
    <main className="page page--wide">
      <SidebarLayout
        label="Filters"
        header={
          <PageHeader
            eyebrow="Inventory"
            title="Your items"
            action={
              <>
                <ShowHideButton
                  label="Filters"
                  icon={<FilterIcon />}
                  shown={filtersShown}
                  inUse={filters.selection.length > 0 || query.trim() !== ''}
                  onToggle={() => setFiltersShown(!filtersShown)}
                />
                {hasBreakdown && (
                  <ShowHideButton
                    label="Breakdown"
                    icon={<TreemapIcon />}
                    shown={breakdown.shown}
                    onToggle={() => breakdown.setShown(!breakdown.shown)}
                  />
                )}
              </>
            }
          >
            {inventory && `${totalItems} items · Steam ID ${inventory.steam_id}`}
          </PageHeader>
        }
        sidebar={
          <InventoryFilters
            query={query}
            onQueryChange={setQuery}
            tree={tree}
            filters={filters}
          />
        }
        sidebarShown={filtersShown}
      >
        <div className="inventory-status">
          {errors.map((message) => (
            <p key={message} className="error-text" role="alert">{message}</p>
          ))}
          {breakdown.error && <p className="error-text" role="alert">{breakdown.error}</p>}
          {inventory && visible.length === 0 && (
            <p className="muted">{rows.length ? 'No items match.' : 'Your inventory is empty.'}</p>
          )}
        </div>

        <div className="card-grid">
          {hasBreakdown && breakdown.shown && (
            <InventoryBreakdown
              title={breakdownTitle(tiles, filters.selection)}
              tiles={tiles}
              onToggle={filters.toggle}
              onClose={() => breakdown.setShown(false)}
            />
          )}
          {visible.map((row) => (
            <InventoryCard key={row.asset_id} row={row} />
          ))}
        </div>
      </SidebarLayout>
    </main>
  );
}

/** The page before anything has loaded: the same layout with a spinner in each part. */
function InventoryLoading({ filtersShown }) {
  return (
    <main className="page page--wide">
      <SidebarLayout label="Filters" sidebar={<CenteredSpinner size={80} />} sidebarShown={filtersShown}>
        <CenteredSpinner size={170} label="Loading your inventory" />
      </SidebarLayout>
    </main>
  );
}
