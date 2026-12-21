import { useEffect, useState } from 'react';
import { authFetch } from '../api/authFetch';

/** Names per POST /skin-data/items/lookup request (the backend's MAX_LOOKUP_NAMES). */
export const LOOKUP_BATCH_SIZE = 1000;

/**
 * Fetches the item master rows for `names` (market_hash_names) through
 * POST /skin-data/items/lookup, in batches of LOOKUP_BATCH_SIZE, so the
 * inventory page loads only the items the user owns instead of the whole table.
 * Refetches when the set of names changes.
 *
 * Returns { items, loading, error }. Calls `sessionExpired` on a 401.
 */
export function useItemMasterLookup(names, { sessionExpired } = {}) {
  const [state, setState] = useState({ items: [], loading: false, error: null });
  // Stable key so a new array with the same names doesn't refetch.
  const key = [...new Set(names)].sort().join('\n');

  useEffect(() => {
    const unique = key ? key.split('\n') : [];
    if (unique.length === 0) {
      setState({ items: [], loading: false, error: null });
      return undefined;
    }
    let cancelled = false;
    setState((prev) => ({ ...prev, loading: true, error: null }));

    const batches = [];
    for (let i = 0; i < unique.length; i += LOOKUP_BATCH_SIZE) {
      batches.push(unique.slice(i, i + LOOKUP_BATCH_SIZE));
    }
    Promise.all(
      batches.map((batch) =>
        authFetch('/skin-data/items/lookup', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ names: batch }),
        }),
      ),
    )
      .then((responses) => {
        if (cancelled) return;
        setState({ items: responses.flatMap((r) => r.items ?? []), loading: false, error: null });
      })
      .catch((err) => {
        if (cancelled) return;
        if (err.status === 401) sessionExpired?.();
        setState({ items: [], loading: false, error: err.message });
      });
    return () => {
      cancelled = true;
    };
    // sessionExpired is a callback; only the names should trigger a fetch.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return state;
}
