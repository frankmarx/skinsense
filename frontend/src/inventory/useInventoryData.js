import { useCallback, useEffect, useMemo } from 'react';
import { useAuth } from '../auth/AuthProvider';
import { useAsyncData } from '../hooks/useAsyncData';
import { joinWithItemMaster } from './inventoryModel';
import { loadInventory, loadItemPrices } from './inventorySource';
import { lookupItemMaster } from './itemMasterLookup';

/**
 * Everything the inventory page shows, loaded together: the signed-in user's
 * inventory, today's prices, and the item master rows for the items in it.
 *
 * Returns { loading, inventory, rows, prices, errors }. `loading` stays true
 * until all three have loaded or failed. `rows` are joinWithItemMaster's; if
 * the item master fails they are still there, without its details. `inventory`
 * and `prices` are null if they failed, and `errors` has a message for each failure.
 * A 401 also signs the user out.
 */
export function useInventoryData() {
  const { sessionExpired } = useAuth();
  const inventory = useAsyncData(loadInventory);
  const prices = useAsyncData(loadItemPrices);
  const loadItemMaster = useCallback(
    () =>
      lookupItemMaster((inventory.data?.items ?? []).map((item) => item.market_hash_name)).catch((err) => {
        if (err.status === 401) sessionExpired();
        throw err;
      }),
    [inventory.data, sessionExpired],
  );
  const itemMaster = useAsyncData(loadItemMaster);

  const rows = useMemo(
    () => joinWithItemMaster(inventory.data?.items ?? [], itemMaster.data ?? []),
    [inventory.data, itemMaster.data],
  );

  return {
    loading: inventory.loading || prices.loading || itemMaster.loading,
    inventory: inventory.data,
    rows,
    prices: prices.data,
    errors: [
      itemMaster.error && `Couldn't load market data: ${itemMaster.error}`,
      prices.error && `Couldn't load item prices: ${prices.error}`,
      inventory.error && `Couldn't load your inventory: ${inventory.error}`,
    ].filter(Boolean),
  };
}
