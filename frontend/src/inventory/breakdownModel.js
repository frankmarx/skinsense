/**
 * Pure helpers for the inventory breakdown: which tiles it shows for the
 * checked filters, and its title. treemapLayout.js places them.
 */
import { isChecked, matchesSelection } from '../filters/filterSelection';
import { idDepth, idPath, idTrail, pathId } from '../filters/filterTreeModel';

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

/** "Desert Eagle" -> "Desert Eagles". Names that already end in an "s" stay as they are ("USP-S"). */
const pluralBaseItem = (name) => (/s$/i.test(name) ? name : `${name}s`.replace(/Knifes$/, 'Knives'));

/** Most names in the title; past this it says the item types instead. */
const MAX_TITLE_NAMES = 2;

const nameList = new Intl.ListFormat('en-US', { type: 'conjunction' });

/** How deep the tiles split: the deepest checked level, or item types when nothing is checked. */
const tileDepth = (selection) => Math.max(1, ...selection.map(idDepth));

/**
 * The parts of the tree the breakdown narrows to, as node IDs; empty means the
 * whole tree. A node checked at the deepest level brings in its parent, so it
 * shows among its siblings. Any other checked node is a part by itself.
 */
function shownBranches(selection) {
  const depth = tileDepth(selection);
  if (depth === 1) return [];
  const branches = selection.map((id) => (idDepth(id) === depth ? idTrail(id)[depth - 2] : id));
  return [...new Set(branches)].sort();
}

/** A branch's name in the title: "Pistols", "Desert Eagles", "Karambit Doppler". */
function branchName(id, tiles) {
  const [type, baseItem, ...finish] = idPath(id);
  if (!baseItem) return pluralType(type);
  // One that is a tile itself is a single item (a case), not a group of them.
  const isGroup = finish.length === 0 && !tiles.some((tile) => tile.id === id);
  return isGroup ? pluralBaseItem(baseItem) : [baseItem, ...finish].join(' ');
}

/**
 * What the breakdown is showing, for its title: "All Items" while its tiles
 * are the item types, otherwise what it's narrowed to ("Pistols", "Desert
 * Eagles and Karambits"). `tiles` is breakdownTiles' result for the same selection.
 */
export function breakdownTitle(tiles, selection) {
  const branches = shownBranches(selection);
  if (branches.length === 0) return 'All Items';
  if (branches.length <= MAX_TITLE_NAMES) {
    return nameList.format(branches.map((id) => branchName(id, tiles)));
  }
  const types = [...new Set(branches.map((id) => idPath(id)[0]))];
  return nameList.format(types.map(pluralType));
}

/**
 * The breakdown's tiles for a selection (filterSelection.js), most valuable
 * first. They split at the deepest checked level, inside shownBranches; with
 * nothing checked, they are all the item types.
 *
 * Each is { id, path, value, share, checked }. `share` is out of the whole
 * inventory, 0 to 1, so it doesn't change with the filters.
 */
export function breakdownTiles(items, selection) {
  const depth = tileDepth(selection);
  const branches = shownBranches(selection);
  const total = items.reduce((sum, item) => sum + item.value, 0);

  const tiles = new Map();
  items
    .filter(({ path }) => matchesSelection(branches, pathId(path)))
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

/** Value and share of several tiles together. */
export const sumTiles = (tiles) => ({
  value: tiles.reduce((sum, tile) => sum + tile.value, 0),
  share: tiles.reduce((sum, tile) => sum + tile.share, 0),
});

/**
 * The tiles to draw. Past MAX_TILES, the cheapest are put together in one
 * whose `id` is null, because it can't be clicked.
 *
 * Adds what each is called: `name` is its own label, and `context` the levels
 * between the item type and it, since both an AK-47 and an AWP can be an "Asiimov".
 */
export function drawnTiles(tiles) {
  const named = tiles.map((tile) => ({
    ...tile,
    name: tile.path[tile.path.length - 1],
    context: tile.path.slice(1, -1).join(' '),
  }));
  if (named.length <= MAX_TILES) return named;
  const rest = named.slice(MAX_TILES - 1);
  return [
    ...named.slice(0, MAX_TILES - 1),
    {
      id: null,
      name: `${rest.length} more`,
      context: '',
      checked: rest.some((tile) => tile.checked),
      ...sumTiles(rest),
    },
  ];
}
