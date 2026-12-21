/**
 * Where the home page cards get their data.
 *
 * For now each card reads a spoofed JSON file bundled with the frontend. The
 * files are the guide for the queries that will replace them: keep the
 * shapes the same and only these functions change. Shapes and field
 * meanings: docs/reference/home.md.
 */
import mockOverview from './mockOverview.json';
import mockBigMovers from './mockBigMovers.json';
import mockBestMarkets from './mockBestMarkets.json';

/** Total inventory value over each range. */
export async function loadOverview() {
  return mockOverview;
}

/** The items whose price rose and fell most over each range. */
export async function loadBigMovers() {
  return mockBigMovers;
}

/** The user's most valuable items, with each marketplace's price. */
export async function loadBestMarkets() {
  return mockBestMarkets;
}
