# Inventory

`/inventory` shows the signed-in user's CS2 inventory. For now every user sees the same spoofed inventory, kept in [`frontend/src/inventory/mockInventory.json`](../../frontend/src/inventory/mockInventory.json). Later it will come from a per-user inventory table, filled by a "connect Steam" flow.

## How the page gets it

- `inventorySource.js` `loadInventory()` returns the inventory. Today it returns the JSON file; when the table exists, only this function changes (to call the API).
- `useInventory.js` loads it once per sign-in.
- `useItemMasterLookup.js` fetches the `item_master` rows for the inventory's names only, through `POST /skin-data/items/lookup` ([api.md](api.md)), in batches of 1000.
- `inventoryModel.js` `joinWithItemMaster()` matches each item to those rows by `market_hash_name` = `full_name` (exact match, as the ETLs do). Items with no match still show, marked "Not in item master yet".
- `loadItemPrices()` returns today's price per item, also spoofed ([`mockItemPrices.json`](../../frontend/src/inventory/mockItemPrices.json)): the lowest price across marketplaces, for one copy.
- `InventoryPage.jsx` renders the grid, with the search box and item type list in the sidebar (`InventoryFilters.jsx`); `InventoryCard.jsx` renders one item.

## Breakdown

The square at the top left shows the inventory's value by item type (`InventoryBreakdown.jsx`, with the math in `breakdownModel.js`). An item counts as its price x `amount`, under its `item_type`, or "Other" when the item master has no type for it. Clicking a tile filters the grid to that type, and clicking it again clears the filter. The filter is kept in the URL (`/inventory?type=Rifle`).

Tile size follows value, except that every type is drawn at 2% or more so it can still be seen and clicked. The percentages shown are the real ones.

## File shape

One entry per Steam asset, named after the fields a Steam inventory response gives (`assets` + `descriptions`), so a fetched Steam inventory maps straight in.

```json
{
  "steam_id": "76561198000000001",
  "fetched_at": "2026-12-10T18:00:00Z",
  "items": [
    {
      "asset_id": "38211477201",
      "market_hash_name": "AK-47 | Redline (Field-Tested)",
      "amount": 1,
      "tradable": true,
      "marketable": true,
      "float_value": 0.2213,
      "paint_seed": 661,
      "acquired_at": "2025-03-14T21:05:00Z"
    }
  ]
}
```

| Field | Meaning | Future table column |
|---|---|---|
| `steam_id` | Owner's 64-bit Steam ID | on the user (or the table, per user) |
| `fetched_at` | When the inventory was last read from Steam | sync timestamp |
| `asset_id` | Steam asset ID; unique per item copy in one inventory | primary key with the user |
| `market_hash_name` | Item name as marketplaces send it | resolved to `item_id` (FK to `item_master`) on insert |
| `amount` | Stack size (cases, stickers); 1 for skins | `amount` |
| `tradable`, `marketable` | Steam's trade and market flags | same |
| `float_value`, `paint_seed` | Wear float and pattern; null for items without them. Steam's inventory endpoint doesn't return these (they need an inspect-link lookup) | nullable |
| `acquired_at` | When the item entered the inventory, if known | nullable |
