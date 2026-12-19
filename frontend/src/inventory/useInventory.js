import { useEffect, useState } from 'react';
import { loadInventory } from './inventorySource';

/**
 * Loads the signed-in user's inventory once on mount.
 *
 * Returns { inventory, loading, error }; `inventory` is null until loaded
 * (shape: see inventorySource.js).
 */
export function useInventory() {
  const [state, setState] = useState({ inventory: null, loading: true, error: null });

  useEffect(() => {
    let cancelled = false;
    loadInventory()
      .then((inventory) => !cancelled && setState({ inventory, loading: false, error: null }))
      .catch((err) => !cancelled && setState({ inventory: null, loading: false, error: err.message }));
    return () => {
      cancelled = true;
    };
  }, []);

  return state;
}
