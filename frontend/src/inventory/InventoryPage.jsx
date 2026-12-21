import React, { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useAsyncData } from '../hooks/useAsyncData';
import { valueByType } from './breakdownModel';
import { InventoryBreakdown } from './InventoryBreakdown';
import { InventoryCard } from './InventoryCard';
import { useInventory } from './useInventory';
import { useItemMasterLookup } from './useItemMasterLookup';
import { filterByType, filterInventory, joinWithItemMaster } from './inventoryModel';
import { loadItemPrices } from './inventorySource';
import './inventory.css';

/**
 * /inventory: the signed-in user's inventory as a searchable grid, with its
 * value broken down by item type. The chosen type is kept in the URL
 * (?type=Rifle), so a refresh or the back button keeps it.
 *
 * Each item is enriched from item_master (item type, wear), fetched for the
 * inventory's names only (useItemMasterLookup); items the pipeline doesn't
 * track yet are flagged. The inventory still renders while that loads or if
 * it fails. `sessionExpired` is called on a 401.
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
  const { data: prices, error: pricesError } = useAsyncData(loadItemPrices);
  const [query, setQuery] = useState('');
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedType = searchParams.get('type');
  const selectType = (type) => setSearchParams(type ? { type } : {});

  const rows = useMemo(
    () => joinWithItemMaster(inventory?.items ?? [], itemMaster),
    [inventory, itemMaster],
  );
  const types = useMemo(() => valueByType(rows, prices?.items ?? []), [rows, prices]);
  const visible = filterInventory(filterByType(rows, selectedType), query);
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
          <select
            className="input"
            value={selectedType ?? ''}
            onChange={(e) => selectType(e.target.value || null)}
            aria-label="Item type"
          >
            <option value="">All types</option>
            {types.map(({ type }) => (
              <option key={type} value={type}>{type}</option>
            ))}
          </select>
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
        {pricesError && (
          <p className="error-text" role="alert">Couldn't load item prices: {pricesError}</p>
        )}
        {loading && <p className="muted">Loading inventory…</p>}
        {error && <p className="error-text" role="alert">Couldn't load your inventory: {error}</p>}
        {inventory && visible.length === 0 && (
          <p className="muted">{rows.length ? 'No items match.' : 'Your inventory is empty.'}</p>
        )}
      </div>

      <div className="card-grid">
        {/* Waits for the item types, which come from the item master. */}
        {rows.length > 0 && prices && !itemMasterLoading && (
          <InventoryBreakdown types={types} selectedType={selectedType} onSelect={selectType} />
        )}
        {visible.map((row) => (
          <InventoryCard key={row.asset_id} row={row} />
        ))}
      </div>
    </main>
  );
}
