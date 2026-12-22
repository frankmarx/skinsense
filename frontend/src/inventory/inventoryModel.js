/**
 * Pure helpers that turn raw inventory entries into what the inventory page shows.
 */

import { itemPath } from '../filters/filterTreeModel';

/** Placeholders the backend parser stores when a name has no finish or wear. */
const PLACEHOLDERS = new Set(['Default', 'Unknown']);

/** Item master value, or null when missing or a parser placeholder. */
const masterValue = (value) => (value == null || PLACEHOLDERS.has(value) ? null : value);

/** Type label for items the item master has no type for. */
const OTHER_TYPE = 'Other';

/** What players call a knife with no finish. */
const NO_FINISH_KNIFE = 'Vanilla';

/** Doppler and Gamma Doppler come in phases, which the item's name leaves out. */
const hasPhases = (finish) => /Doppler$/.test(finish ?? '');
const UNKNOWN_PHASE = 'Unknown phase';

/** Market-name prefixes that mark an item's variant. */
const STATTRAK = 'StatTrak™ ';
const SOUVENIR = 'Souvenir ';
const STAR = '★ ';

/**
 * Splits a market_hash_name into display parts, for items the item master
 * doesn't know (yet). Mirrors the backend's parser in
 * backend/chalicelib/etl/shared/market_hash_name.py at a display level:
 * "StatTrak™ AK-47 | Redline (Field-Tested)" ->
 * { baseItem: "AK-47", finish: "Redline", wear: "Field-Tested", statTrak: true, souvenir: false }.
 */
export function parseMarketHashName(name) {
  let rest = name;
  if (rest.startsWith(STAR)) rest = rest.slice(STAR.length);
  const statTrak = rest.startsWith(STATTRAK);
  if (statTrak) rest = rest.slice(STATTRAK.length);
  const souvenir = rest.startsWith(SOUVENIR);
  if (souvenir) rest = rest.slice(SOUVENIR.length);

  const wearMatch = rest.match(/\s\(([^)]+)\)$/);
  const wear = wearMatch ? wearMatch[1] : null;
  if (wearMatch) rest = rest.slice(0, wearMatch.index);

  const [baseItem, ...finishParts] = rest.split(' | ');
  const finish = finishParts.length ? finishParts.join(' | ') : null;
  return { baseItem, finish, wear, statTrak, souvenir };
}

/**
 * Joins inventory entries to item master rows by market_hash_name
 * (item_master.full_name, matched exactly, as the ETLs do).
 *
 * Returns one row per entry with display fields: { ...entry, itemId,
 * itemType, baseItem, finish, phase, wear, statTrak, souvenir, inItemMaster,
 * path }. Item master values win; the parsed name fills in for unmatched items.
 * `path` is the row's place in the filter tree (filterTreeModel.js), under "Other"
 * when it has no item type.
 */
export function joinWithItemMaster(entries, itemMaster) {
  const byName = new Map(itemMaster.map((item) => [item.full_name, item]));
  return entries.map((entry) => {
    const parsed = parseMarketHashName(entry.market_hash_name);
    const master = byName.get(entry.market_hash_name);
    const itemType = master?.item_type ?? null;
    const baseItem = master?.base_item ?? parsed.baseItem;
    const finish =
      masterValue(master?.finish) ??
      parsed.finish ??
      (entry.market_hash_name.startsWith(STAR) ? NO_FINISH_KNIFE : null);
    const phase = entry.phase ?? (hasPhases(finish) ? UNKNOWN_PHASE : null);
    return {
      ...entry,
      itemId: master?.item_id ?? null,
      itemType,
      baseItem,
      finish,
      phase,
      wear: masterValue(master?.wear) ?? parsed.wear,
      statTrak: master?.stat_track ?? parsed.statTrak,
      souvenir: parsed.souvenir,
      inItemMaster: Boolean(master),
      path: itemPath({ itemType: itemType ?? OTHER_TYPE, baseItem, finish, phase }),
    };
  });
}

/** Case-insensitive search over the full market name. */
export function searchInventory(rows, query) {
  const q = query.trim().toLowerCase();
  if (!q) return rows;
  return rows.filter((row) => row.market_hash_name.toLowerCase().includes(q));
}
