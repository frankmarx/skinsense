/**
 * Pure helpers that turn raw inventory entries into what the inventory page shows.
 */

/** Placeholders the backend parser stores when a name has no finish or wear. */
const PLACEHOLDERS = new Set(['Default', 'Unknown']);

/** Item master value, or null when missing or a parser placeholder. */
const masterValue = (value) => (value == null || PLACEHOLDERS.has(value) ? null : value);

/** Type label for items the item master has no type for. */
const OTHER_TYPE = 'Other';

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
 * itemType, typeLabel ("Other" when there is no itemType), baseItem, finish, wear, statTrak, souvenir, inItemMaster }.
 * Item master values win; the parsed name fills in for unmatched items.
 */
export function joinWithItemMaster(entries, itemMaster) {
  const byName = new Map(itemMaster.map((item) => [item.full_name, item]));
  return entries.map((entry) => {
    const parsed = parseMarketHashName(entry.market_hash_name);
    const master = byName.get(entry.market_hash_name);
    return {
      ...entry,
      itemId: master?.item_id ?? null,
      itemType: master?.item_type ?? null,
      typeLabel: master?.item_type ?? OTHER_TYPE,
      baseItem: master?.base_item ?? parsed.baseItem,
      finish: masterValue(master?.finish) ?? parsed.finish,
      wear: masterValue(master?.wear) ?? parsed.wear,
      statTrak: master?.stat_track ?? parsed.statTrak,
      souvenir: parsed.souvenir,
      inItemMaster: Boolean(master),
    };
  });
}

/** How many items the user owns of each type, by name: [{ type, count }]. */
export function countByType(rows) {
  const counts = new Map();
  rows.forEach((row) => counts.set(row.typeLabel, (counts.get(row.typeLabel) ?? 0) + row.amount));
  return [...counts]
    .map(([type, count]) => ({ type, count }))
    .sort((a, b) => a.type.localeCompare(b.type));
}

/** Rows of one item type (`typeLabel`); every row when `type` is null. */
export function filterByType(rows, type) {
  return type ? rows.filter((row) => row.typeLabel === type) : rows;
}

/** Case-insensitive search over the full market name. */
export function filterInventory(rows, query) {
  const q = query.trim().toLowerCase();
  if (!q) return rows;
  return rows.filter((row) => row.market_hash_name.toLowerCase().includes(q));
}
