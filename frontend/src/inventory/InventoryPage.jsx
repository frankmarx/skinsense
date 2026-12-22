import React, { useMemo, useState } from 'react';
import { CenteredSpinner } from '../components/Spinner';
import { SidebarLayout } from '../components/SidebarLayout';
import { matchesSelection } from '../filters/filterSelection';
import { buildFilterTree, pathId } from '../filters/filterTreeModel';
import { useFilterSelection } from '../filters/useFilterSelection';
import { useAsyncData } from '../hooks/useAsyncData';
import { breakdownTiles, breakdownTitle, valueItems } from './breakdownModel';
import { InventoryBreakdown } from './InventoryBreakdown';
import { InventoryFilters } from './InventoryFilters';
import { InventoryCard } from './InventoryCard';
import { useInventory } from './useInventory';
import { useItemMasterLookup } from './useItemMasterLookup';
import { joinWithItemMaster, searchInventory } from './inventoryModel';
import { loadItemPrices } from './inventorySource';
import './inventory.css';

/**
 * /inventory: the signed-in user's inventory as a grid, with a
 * breakdown of its value and the filters in a sidebar. The filter tree and the
 * breakdown share one selection (useFilterSelection), so either can change it.
 *
 * Each item is enriched from item_master (item type, wear), fetched for the
 * inventory's names only (useItemMasterLookup); items the pipeline doesn't
 * track yet are flagged. The page shows once everything has loaded, and the
 * inventory still renders if the item master or the prices fail. `sessionExpired` is called on a 401.
 */
export function InventoryPage({ sessionExpired }) {
  const { inventory, loading, error } = useInventory();
  const names = useMemo(
    () => (inventory?.items ?? []).map((item) => item.market_hash_name),
    [inventory],
  );
  const {
    items: itemMaster,
    loading: itemMasterLoading,
    error: itemMasterError,
  } = useItemMasterLookup(names, { sessionExpired });
  const { data: prices, loading: pricesLoading, error: pricesError } = useAsyncData(loadItemPrices);
  const [query, setQuery] = useState('');

  const rows = useMemo(
    () => joinWithItemMaster(inventory?.items ?? [], itemMaster),
    [inventory, itemMaster],
  );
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

  if (loading || pricesLoading || itemMasterLoading) return <InventoryLoading />;

  return (
    <main className="page page--wide">
      <SidebarLayout
        label="Filters"
        sidebar={
          <InventoryFilters
            query={query}
            onQueryChange={setQuery}
            tree={tree}
            filters={filters}
          />
        }
      >
        <header className="page-header">
          <div>
            <span className="eyebrow">Inventory</span>
            <h2>Your items</h2>
            {inventory && (
              <p className="muted">
                {totalItems} items · Steam ID {inventory.steam_id}
              </p>
            )}
          </div>
        </header>

        <div className="inventory-status">
          {itemMasterError && (
            <p className="error-text" role="alert">Couldn't load market data: {itemMasterError}</p>
          )}
          {pricesError && (
            <p className="error-text" role="alert">Couldn't load item prices: {pricesError}</p>
          )}
          {error && <p className="error-text" role="alert">Couldn't load your inventory: {error}</p>}
          {inventory && visible.length === 0 && (
            <p className="muted">{rows.length ? 'No items match.' : 'Your inventory is empty.'}</p>
          )}
        </div>

        <div className="card-grid">
          {rows.length > 0 && prices && (
            <InventoryBreakdown
              title={breakdownTitle(tiles, filters.selection)}
              tiles={tiles}
              onToggle={filters.toggle}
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

/** The page before anything has loaded: the same layout with a spinner on each side. */
function InventoryLoading() {
  return (
    <main className="page page--wide">
      <SidebarLayout label="Filters" sidebar={<CenteredSpinner size={48} />}>
        <CenteredSpinner size={112} label="Loading your inventory" />
      </SidebarLayout>
    </main>
  );
}
