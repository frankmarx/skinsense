/** Smallest share of the square a tile is drawn at, so cheap ones can still be seen and clicked. */
const MIN_DRAWN_SHARE = 0.02;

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
