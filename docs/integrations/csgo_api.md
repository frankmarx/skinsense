# CSGO-API (skin catalog)

Not a marketplace: the game's own skin data (from CS2's `items_game.txt`), published as static JSON by the community project [ByMykel/CSGO-API](https://github.com/ByMykel/CSGO-API). We use it for the game's IDs of each skin, which marketplaces like CSFloat filter listings by.

| | |
|---|---|
| `datasource_id` | `4` |
| Slug | `csgo_api` |
| Base URL | `https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en` |
| Auth | none |
| Price units | no prices |
| Code | `connectors/csgo_api/`, `etl/csgo_api/` |

Bronze keys are `csgo_api/<feed>/<op_id>.json.gz`.

## Feeds

### `parent_item_master`

- `GET /skins.json`: about 2.2k records, 5 MB. One record per skin and paint, so a Doppler-style finish appears once per phase.
- Manual only (Control Center "Load skin catalog", or `dev-scripts/run_job.py`). Run it after a CS2 update adds skins.
- Fields used: `name` (`★ Karambit | Doppler`, no wear), `weapon.weapon_id` (the `def_index`), `paint_index` (a string; missing for vanilla knives) and `phase` (`Phase 2`, `Ruby`, `Emerald`, or null).
- The name is parsed like a market_hash_name into `base_item` and `finish`, so catalog skins land on the same `parent_item_master` row as item_master's. Writes `parent_item_master.def_index` and one `parent_item_paint` row per record (vanilla knives get `paint_index` 0). Parents for skins nobody lists yet are created too. Nothing is deleted.
- The silver log ends with two coverage lines: catalog skins with no item_master rows yet, and parents from item_master the catalog doesn't list (`def_index` NULL). A nonzero second count usually means a name that differs between the catalog and the marketplaces.

## Notes

- Community-maintained: the data can lag a game update by a few days, and the file layout could change. Check the license before building anything public on it.
- Also published but not ingested: stickers, cases, agents, collections, and `min_float`/`max_float` per skin (in `skins.json`).
