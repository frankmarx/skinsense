/** Pure helpers for ValueChart: axis ticks and which dates to label. */

const TARGET_STEPS = 3;

/**
 * Round-numbered axis ticks that cover every value: [4210.5, 4268.1] ->
 * [4200, 4220, 4240, 4260, 4280]. The first and last tick are the axis ends.
 */
export function niceTicks(values) {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const roughStep = (max - min || Math.abs(max) * 0.1 || 1) / TARGET_STEPS;
  const magnitude = 10 ** Math.floor(Math.log10(roughStep));
  const step = magnitude * [1, 2, 5, 10].find((m) => m * magnitude >= roughStep);
  const first = Math.floor(min / step);
  const last = Math.max(Math.ceil(max / step), first + 1);
  return Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step);
}

/** Indexes of the points whose dates are labeled: the first, middle and last. */
export function labeledIndexes(count) {
  return [...new Set([0, Math.floor((count - 1) / 2), count - 1])];
}
