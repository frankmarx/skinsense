/**
 * Where the signed-in user's inventory comes from.
 *
 * For now it is the spoofed inventory in mockInventory.json, bundled with
 * the frontend. Later this becomes an API call (a per-user inventory table,
 * filled by the "connect Steam" flow); keep the return shape the same and
 * nothing that renders the inventory has to change.
 *
 * Shape (one entry per Steam asset; see docs/reference/inventory.md):
 *   { steam_id, fetched_at, items: [{ asset_id, market_hash_name, amount,
 *     tradable, marketable, float_value, paint_seed, phase, acquired_at }] }
 */
import mockInventory from './mockInventory.json';
import mockItemPrices from './mockItemPrices.json';

/** Returns the user's inventory. Async so callers are ready for the API. */
export async function loadInventory() {
  return mockInventory;
}

/**
 * Returns today's price of each item the user owns, also spoofed for now:
 * { as_of, items: [{ market_hash_name, phase, price }] }. `price` is for one
 * copy, the lowest across marketplaces.
 */
export async function loadItemPrices() {
  return mockItemPrices;
}
