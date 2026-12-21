import { useAsyncData } from '../hooks/useAsyncData';
import { loadInventory } from './inventorySource';

/**
 * Loads the signed-in user's inventory once on mount.
 *
 * Returns { inventory, loading, error }; `inventory` is null until loaded
 * (shape: see inventorySource.js).
 */
export function useInventory() {
  const { data, loading, error } = useAsyncData(loadInventory);
  return { inventory: data, loading, error };
}
