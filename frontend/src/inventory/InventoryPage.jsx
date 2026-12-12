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
    <main className="page">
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
        <div className="toolbar">
          <input
            type="search"
            className="input"
            placeholder="Search your items"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search your items"
          />
        </div>
      </header>

      <div className="inventory-status">
        {itemMasterLoading && <p className="muted">Loading market data…</p>}
        {itemMasterError && (
          <p className="error-text" role="alert">Couldn't load market data: {itemMasterError}</p>
        )}
        {loading && <p className="muted">Loading inventory…</p>}
        {error && <p className="error-text" role="alert">Couldn't load your inventory: {error}</p>}
        {inventory && visible.length === 0 && (
          <p className="muted">{query ? 'No items match your search.' : 'Your inventory is empty.'}</p>
        )}
      </div>

      <div className="card-grid">
        {visible.map((row) => (
          <InventoryCard key={row.asset_id} row={row} />
        ))}
      </div>
    </main>
  );
}
