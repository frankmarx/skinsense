import React, { useMemo, useState } from 'react';
import { InventoryCard } from './InventoryCard';
import { useInventory } from './useInventory';
import { filterInventory, joinWithItemMaster } from './inventoryModel';
import './inventory.css';

/**
 * The home page: the signed-in user's inventory as a searchable grid.
 *
 * `itemMaster` is the list from GET /skin-data/items; it enriches each item
 * (item type, wear) and flags items the pipeline doesn't track yet. The
 * inventory still renders while it loads or if it fails.
 */
export function InventoryPage({ itemMaster, itemMasterLoading, itemMasterError }) {
  const { inventory, loading, error } = useInventory();
  const [query, setQuery] = useState('');

  const rows = useMemo(
    () => joinWithItemMaster(inventory?.items ?? [], itemMaster),
    [inventory, itemMaster],
  );
  const visible = filterInventory(rows, query);
  const totalItems = rows.reduce((sum, row) => sum + row.amount, 0);

  return (
    <main className="inventory-page">
      <section className="inventory-toolbar">
        <div>
          <h2>Your inventory</h2>
          {inventory && (
            <p className="inventory-summary">
              {totalItems} items · Steam ID {inventory.steam_id}
            </p>
          )}
        </div>
        <input
          type="search"
          className="inventory-search"
          placeholder="Search your items"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          aria-label="Search your items"
        />
      </section>

      {itemMasterLoading && <p className="inventory-status">Loading market data…</p>}
      {itemMasterError && (
        <p className="inventory-status" role="alert">Couldn't load market data: {itemMasterError}</p>
      )}

      {loading && <p className="inventory-status">Loading inventory…</p>}
      {error && <p className="inventory-status" role="alert">Couldn't load your inventory: {error}</p>}
      {inventory && visible.length === 0 && (
        <p className="inventory-status">{query ? 'No items match your search.' : 'Your inventory is empty.'}</p>
      )}

      <div className="inventory-grid">
        {visible.map((row) => (
          <InventoryCard key={row.asset_id} row={row} />
        ))}
      </div>
    </main>
  );
}
