/** Display formatting shared by the home and inventory pages. Dollars and percents in, text out. */

const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const signedDollars = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  signDisplay: 'exceptZero',
});
const signedNumber = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  signDisplay: 'exceptZero',
});
// Days are calendar dates with no time, so they must not shift with the viewer's time zone.
const shortDay = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
const fullDay = new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeZone: 'UTC' });

/** 1846 -> "$1,846.00" */
export const formatDollars = (value) => dollars.format(value);

/** 57.6 -> "+$57.60" */
export const formatDollarChange = (value) => signedDollars.format(value);

/** 1.37 -> "+1.37%" */
export const formatPercentChange = (value) => `${signedNumber.format(value)}%`;

/** "2026-12-21" -> "Dec 21" */
export const formatDay = (day) => shortDay.format(new Date(day));

/** "2026-12-21" -> "Dec 21, 2026" */
export const formatFullDay = (day) => fullDay.format(new Date(day));

/** An item's name with its phase, which market names leave out: "★ Bayonet | Doppler (Factory New), Phase 2". */
export const formatItemName = ({ market_hash_name: name, phase }) => (phase ? `${name}, ${phase}` : name);
