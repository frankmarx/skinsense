/**
 * Pure helpers for the inventory breakdown: which tiles it shows for the
 * checked filters, and the treemap layout that draws them.
 */
import { isChecked } from '../filters/filterSelection';
import { idDepth, idTrail, pathId } from '../filters/filterTreeModel';

/** Smallest share of the square a tile is drawn at, so cheap ones can still be seen and clicked. */
const MIN_DRAWN_SHARE = 0.02;

/** Most tiles drawn at once; the cheapest beyond this are put together in one. */
const MAX_TILES = 16;

/** Prices are per name and phase: a Ruby and a Phase 2 share a name but not a price. */
const priceKey = ({ market_hash_name: name, phase }) => JSON.stringify([name, phase ?? null]);

/**
 * What each joinWithItemMaster row is worth: [{ path, value }]. `prices` is
 * [{ market_hash_name, phase, price }]. Items without a price count as 0.
 */
export function valueItems(rows, prices) {
  const priceByKey = new Map(prices.map((item) => [priceKey(item), item.price]));
  return rows.map((row) => ({
    path: row.path,
    value: (priceByKey.get(priceKey(row)) ?? 0) * row.amount,
  }));
}

/** Item types whose plural isn't the name plus "s". */
const PLURALS = {
  Equipment: 'Equipment',
  Gloves: 'Gloves',
  Graffiti: 'Graffiti',
  Knife: 'Knives',
  Other: 'Other Items',
  Pass: 'Passes',
  Patch: 'Patches',
};
const pluralType = (type) => PLURALS[type] ?? `${type}s`;

const typeList = new Intl.ListFormat('en-US', { type: 'conjunction' });

/** How deep the tiles split: the deepest checked level, or item types when nothing is checked. */
const tileDepth = (selection) => Math.max(1, ...selection.map(idDepth));

/**
 * What the breakdown is showing, for its title: "All Items" while its tiles
 * are the item types, otherwise the types it's down to ("Knives", "Pistols
 * and Rifles"). `tiles` is breakdownTiles' result for the same selection.
 */
export function breakdownTitle(tiles, selection) {
  if (tileDepth(selection) === 1) return 'All Items';
  const types = [...new Set(tiles.map((tile) => tile.path[0]))].sort();
  return typeList.format(types.map(pluralType));
}

/**
 * The breakdown's tiles for a selection (filterSelection.js), most valuable
 * first. They split at the deepest checked level, inside the item types that
 * have something checked; with nothing checked, they are all the item types.
 *
 * Each is { id, path, value, share, checked }. `share` is out of the whole
 * inventory, 0 to 1, so it doesn't change with the filters.
 */
export function breakdownTiles(items, selection) {
  const depth = tileDepth(selection);
  const touchedTypes = selection.map((id) => idTrail(id)[0]);
  const total = items.reduce((sum, item) => sum + item.value, 0);

  const tiles = new Map();
  items
    .filter(({ path }) => depth === 1 || touchedTypes.includes(pathId(path.slice(0, 1))))
    .forEach(({ path, value }) => {
      const tilePath = path.slice(0, depth);
      const id = pathId(tilePath);
      const tile = tiles.get(id) ?? { id, path: tilePath, value: 0, checked: isChecked(selection, id) };
      tiles.set(id, { ...tile, value: tile.value + value });
    });
  return [...tiles.values()]
    .map((tile) => ({ ...tile, share: total ? tile.value / total : 0 }))
    .sort((a, b) => b.value - a.value);
}

/**
 * Splits tiles into the ones to draw on their own and the cheapest `rest`,
 * which is empty unless there are more than MAX_TILES.
 */
export function splitSmallest(tiles) {
  if (tiles.length <= MAX_TILES) return { shown: tiles, rest: [] };
  return { shown: tiles.slice(0, MAX_TILES - 1), rest: tiles.slice(MAX_TILES - 1) };
}

/** The worst width-to-height ratio in a strip of tiles `length` long (1 is square). */
function worstRatio(areas, length) {
  const depth = areas.reduce((sum, area) => sum + area, 0) / length;
  return Math.max(...areas.map((area) => {
    const side = area / depth;
    return Math.max(side / depth, depth / side);
  }));
}

/**
 * Squarified treemap: lays `values` (largest first) out in a width x height
 * box, as close to square as possible. Returns one { left, top, width,
 * height } per value, in percent of the box.
 */
export function treemapLayout(values, width, height) {
  const total = values.reduce((sum, value) => sum + value, 0) || 1;
  const weights = values.map((value) => Math.max(value / total, MIN_DRAWN_SHARE));
  const totalWeight = weights.reduce((sum, weight) => sum + weight, 0);
  const areas = weights.map((weight) => (weight / totalWeight) * width * height);

  const boxes = [];
  let free = { x: 0, y: 0, width, height };
  while (boxes.length < areas.length) {
    const start = boxes.length;
    const length = Math.min(free.width, free.height);
    let end = start + 1;
    while (
      end < areas.length &&
      worstRatio(areas.slice(start, end + 1), length) <= worstRatio(areas.slice(start, end), length)
    ) {
      end += 1;
    }

    // Lay the strip along the free space's shorter side, then carry on in what's left.
    const depth = areas.slice(start, end).reduce((sum, area) => sum + area, 0) / length;
    const vertical = free.width >= free.height;
    let offset = 0;
    for (let i = start; i < end; i += 1) {
      const side = areas[i] / depth;
      const x = vertical ? free.x : free.x + offset;
      const y = vertical ? free.y + offset : free.y;
      boxes.push({
        left: (x / width) * 100,
        top: (y / height) * 100,
        width: ((vertical ? depth : side) / width) * 100,
        height: ((vertical ? side : depth) / height) * 100,
      });
      offset += side;
    }
    free = vertical
      ? { ...free, x: free.x + depth, width: free.width - depth }
      : { ...free, y: free.y + depth, height: free.height - depth };
  }
  return boxes;
}
