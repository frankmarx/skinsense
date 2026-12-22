# Inventory

`/inventory` shows the signed-in user's CS2 inventory. For now every user sees the same spoofed inventory (real item names, invented floats and dates), kept in [`frontend/src/inventory/mockInventory.json`](../../frontend/src/inventory/mockInventory.json). Later it will come from a per-user inventory table, filled by a "connect Steam" flow.

## How the page gets it

- `inventorySource.js` `loadInventory()` returns the inventory. Today it returns the JSON file; when the table exists, only this function changes (to call the API).
- `useInventoryData.js` loads everything the page needs (the inventory, prices and item master rows) and gives the page the finished rows, one `loading` flag and the errors.
- `itemMasterLookup.js` fetches the `item_master` rows for the inventory's names only, through `POST /skin-data/items/lookup` ([api.md](api.md)), in batches of 1000.
- `inventoryModel.js` `joinWithItemMaster()` matches each item to those rows by `market_hash_name` = `full_name` (exact match, as the ETLs do). Items with no match still show, marked "Not in item master yet".
- `loadItemPrices()` returns today's price per item and phase, also spoofed ([`mockItemPrices.json`](../../frontend/src/inventory/mockItemPrices.json)): the lowest price across marketplaces, for one copy.
- `InventoryPage.jsx` renders the grid, with the search box and filter tree in the sidebar (`InventoryFilters.jsx`); `InventoryCard.jsx` renders one item.

Nothing shows until the inventory, item master rows and prices have all loaded or failed. Until then there is a spinner in the middle of the page, and one in the sidebar if it's shown. If the item master or prices fail, the items still show, with a message.

## Filters

The filter button beside the page title shows and hides the sidebar. It starts on when the sidebar fits beside the items, and off on small screens, where the sidebar would push the items down. That isn't saved. While the sidebar is hidden, a dot on the button means a filter or search is still on.

The sidebar's checkbox tree goes Item Type, Base Item, Finish, Phase. The code is in `frontend/src/filters/` and knows nothing about inventories, so other pages can use it with any list of items.

- **Levels:** an item skips levels it doesn't have (a case has no finish) or that repeat the one above (a sticker's type and base item are both "Sticker"). Items the item master has no type for are under "Other", knives without a finish are "Vanilla", and a Doppler whose phase isn't known is "Unknown phase".
- **Checkboxes:** checking a node checks everything under it. A dash means only part of it is checked. Checking everything under a node one by one is the same as checking the node.
- **Matching:** an item shows if any checked node contains it. With nothing checked, everything shows.
- **URL:** the checked nodes are kept in the address (`/inventory?filter=Pistol&filter=Rifle/AK-47`).

Wear, StatTrak and Souvenir are not in the tree because they apply across it.

The list of checked nodes in the URL is the only filter state. Everything else is worked out from it, so the tree, the cards and the breakdown can't disagree:

| File | Job |
|---|---|
| `filterTreeModel.js` | Builds the tree and each node's ID (`Rifle/AK-47`) |
| `filterSelection.js` | The rules: what checking and unchecking do, and which items match |
| `useFilterSelection.js` | Keeps the checked nodes in the URL |
| `FilterTree.jsx` | Draws the tree; has no rules in it |

## Breakdown

The square at the top left shows what the inventory's value is made of (`InventoryBreakdown.jsx`; `breakdownModel.js` picks the tiles and `treemapLayout.js` places them). An item counts as its price x `amount`. The button beside the page title shows and hides it, and so does the X on its corner (hide only). The choice is saved on the account ([flows/accounts.md](../flows/accounts.md#settings)).

The tiles split at the deepest checked level. What's checked at that level shows next to its siblings: check two Desert Eagle finishes and the box shows every Desert Eagle finish, with those two lit and the others dimmed. Anything checked higher up shows in full. Clicking a tile is the same as clicking its checkbox in the tree.

| Checked | Tiles |
|---|---|
| Nothing | Every item type |
| Pistol | Every item type, Pistol lit |
| AK-47 | Every rifle by base item, AK-47 lit |
| Pistol and AK-47 | Every pistol and rifle by base item, the pistols and AK-47 lit |
| Desert Eagle Blaze | Every Desert Eagle by finish, Blaze lit |
| Desert Eagle Blaze and Glock-18 | Every Desert Eagle and Glock-18 by finish, Blaze and the Glock-18s lit |

The title says what it's showing: "All Items" while the tiles are item types, otherwise what it's narrowed to ("Pistols", "Desert Eagles and Karambits"). With more than two names it says the item types instead.

Percentages are always out of the whole inventory. Tile size follows value, except that every tile is drawn at 2% or more of the square so it can still be seen and clicked. Past 16 tiles, the cheapest are put together in one that can't be clicked.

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
      "phase": null,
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
| `phase` | Doppler phase (`Phase 2`, `Ruby`), named as in `parent_item_paint.phase`; null for other finishes. The market name doesn't include it: it comes from the item's paint index (the same inspect-link lookup) | nullable |
| `acquired_at` | When the item entered the inventory, if known | nullable |
