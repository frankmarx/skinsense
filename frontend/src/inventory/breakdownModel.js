/**
 * Pure helpers for the inventory breakdown: value per item type, and the
 * treemap layout that draws it.
 */

/** Smallest share of the square a type is drawn at, so cheap types can still be seen and clicked. */
const MIN_DRAWN_SHARE = 0.02;

/**
 * Totals the value of joinWithItemMaster rows by item type. `prices` is
 * [{ market_hash_name, price }]. Returns [{ type, value, share }], most
 * valuable first; `share` is 0 to 1. Items without a price count as 0.
 */
export function valueByType(rows, prices) {
  const priceByName = new Map(prices.map((item) => [item.market_hash_name, item.price]));
  const totals = new Map();
  rows.forEach((row) => {
    const value = (priceByName.get(row.market_hash_name) ?? 0) * row.amount;
    totals.set(row.typeLabel, (totals.get(row.typeLabel) ?? 0) + value);
  });
  const total = [...totals.values()].reduce((sum, value) => sum + value, 0);
  return [...totals]
    .map(([type, value]) => ({ type, value, share: total ? value / total : 0 }))
    .sort((a, b) => b.value - a.value);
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
 * Squarified treemap: places one tile per type in a width x height box, with
 * tiles as close to square as possible. Returns the types in order, each with
 * { left, top, width, height } in percent of the box.
 */
export function treemapTiles(types, width, height) {
  const weights = types.map((entry) => Math.max(entry.share, MIN_DRAWN_SHARE));
  const totalWeight = weights.reduce((sum, weight) => sum + weight, 0);
  const areas = weights.map((weight) => (weight / totalWeight) * width * height);

  const tiles = [];
  let box = { x: 0, y: 0, width, height };
  while (tiles.length < types.length) {
    const start = tiles.length;
    const length = Math.min(box.width, box.height);
    let end = start + 1;
    while (
      end < areas.length &&
      worstRatio(areas.slice(start, end + 1), length) <= worstRatio(areas.slice(start, end), length)
    ) {
      end += 1;
    }

    // Lay the strip along the box's shorter side, then carry on in what's left.
    const depth = areas.slice(start, end).reduce((sum, area) => sum + area, 0) / length;
    const vertical = box.width >= box.height;
    let offset = 0;
    for (let i = start; i < end; i += 1) {
      const side = areas[i] / depth;
      const x = vertical ? box.x : box.x + offset;
      const y = vertical ? box.y + offset : box.y;
      tiles.push({
        ...types[i],
        left: (x / width) * 100,
        top: (y / height) * 100,
        width: ((vertical ? depth : side) / width) * 100,
        height: ((vertical ? side : depth) / height) * 100,
      });
      offset += side;
    }
    box = vertical
      ? { ...box, x: box.x + depth, width: box.width - depth }
      : { ...box, y: box.y + depth, height: box.height - depth };
  }
  return tiles;
}
