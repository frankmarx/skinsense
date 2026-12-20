# Item master sync

How a source's item list becomes `item_master` and `parent_item_master` rows. Code: `sync_item_master`, then `link_parent_items`, both in `backend/chalicelib/etl/shared/item_master.py`. They are separate calls: each item_master silver transform calls one after the other in the same transaction. Columns are in [reference/schema.md](../reference/schema.md#item_master).

## Who calls it

| Caller | Names | `item_type` |
|---|---|---|
| Skinport `item_master` silver | about 37.7k, the full catalog (`/v1/items`), Doppler phases collapsed to one name | written on new rows only |
| market.csgo.com `item_master` silver | about 27.8k, every name with a live offer (from the listing-details Parquet snapshot) | replaces the stored one (preferred source) |

Every other transform (day listings, listing details) only inserts names it hasn't seen, through `bulk_get_or_create_items`; the shared upserts (`day_listing.py`, `listing_detail.py`) then call the same parent step (5 below).

## Steps

All in the job's one transaction. A failure rolls back everything, parents included.

1. **Lock.** Take the item_master advisory lock, so two loads can't insert the same new name at once. It is held until the transaction ends.
2. **Look up.** Find the existing rows for the given names by exact `full_name`, 5,000 names per query. A name with duplicate rows matches all of them.
3. **Compare.** For each matched row, parse the name (`etl/shared/market_hash_name.py`) for `base_item`, `finish`, `wear`, `stat_track`, `souvenir`, and apply the `item_type` rule above. A row whose values differ is queued for update with `upd_op_id` set to this operation.
4. **Write.** Updates go out 1,000 rows per statement (`UPDATE ... FROM unnest(...)`); new names are inserted 1,000 rows per multi-row `INSERT`. Never one statement per row: from outside AWS each round trip to Neon is tens of milliseconds.
5. **Link parents.** The transform calls `link_parent_items` next. It takes the same lock (re-entrant) and runs three set-based statements over the whole table:
   1. Insert a `parent_item_master` row for every (`base_item`, `finish`) of an in-scope item that has none. In scope: a real wear, or a name starting with `★`.
   2. Point every in-scope row at its parent, re-linking rows whose `base_item`/`finish` changed.
   3. Clear the parent of rows that are no longer in scope.
6. **Report.** Both calls return counts, and the transform logs one line, e.g. `found 27,512 matched items in item_master; updated 310 of the matched items; inserted 254 new items (...); parents: 12 new, 254 items linked, 0 unlinked`.

The sync and the parent link are logged as two steps (see [pipeline-run.md](pipeline-run.md#text-logs)):

```
[job=1173e167 op=0f21740e] Starting Item Master Sync.
[job=1173e167 op=0f21740e] [Item Master Sync] Waiting for item_master lock.
[job=1173e167 op=0f21740e] [Item Master Sync] Found 37,355 distinct item names in bronze data.
[job=1173e167 op=0f21740e] [Item Master Sync] Matched 37,355 items to item_master.
[job=1173e167 op=0f21740e] [Item Master Sync] Inserted 0 new items to item_master.
[job=1173e167 op=0f21740e] [Item Master Sync] Updated 18,818 matched items in item_master.
[job=1173e167 op=0f21740e] Finished Item Master Sync.
[job=1173e167 op=0f21740e] Starting Parent Item Link.
[job=1173e167 op=0f21740e] [Parent Item Link] Found 9,412 skins in item_master.
[job=1173e167 op=0f21740e] [Parent Item Link] Matched 9,411 skins to existing parents.
[job=1173e167 op=0f21740e] [Parent Item Link] Linked 11 items to parents (1 new parents).
[job=1173e167 op=0f21740e] Finished Parent Item Link.
```

"Unlinked N items" appears only when N is not 0.

## Things to know

- `track_listings` and `parent_item_id` are never set from a source's data; the sync only touches `item_type` and the name-derived columns, and the parent step only touches `parent_item_id`.
- A parser change shows up as a burst of updates on the next sync (every row whose parsed values changed), then settles to near zero.
- Re-running a sync with the same input changes nothing.
