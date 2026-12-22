import { authFetch } from '../api/authFetch';

/** Names per POST /skin-data/items/lookup request (the backend's MAX_LOOKUP_NAMES). */
const LOOKUP_BATCH_SIZE = 1000;

/**
 * Fetches the item master rows for `names` (market_hash_names), in batches,
 * so the inventory page loads only the items the user owns instead of the
 * whole table.
 */
export async function lookupItemMaster(names) {
  const unique = [...new Set(names)];
  const batches = [];
  for (let i = 0; i < unique.length; i += LOOKUP_BATCH_SIZE) {
    batches.push(unique.slice(i, i + LOOKUP_BATCH_SIZE));
  }
  const responses = await Promise.all(
    batches.map((batch) =>
      authFetch('/skin-data/items/lookup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ names: batch }),
      }),
    ),
  );
  return responses.flatMap((response) => response.items ?? []);
}
