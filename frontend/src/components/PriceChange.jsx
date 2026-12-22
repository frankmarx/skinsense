import React from 'react';
import { formatDollarChange, formatPercentChange } from '../utils/format';

const directionOf = (change) => {
  if (change > 0) return 'up';
  if (change < 0) return 'down';
  return 'flat';
};

/** A price change in dollars and percent, colored by direction: "+$57.60 (+1.37%)". */
export function PriceChange({ change, percent }) {
  return (
    <span className={`price-change price-change--${directionOf(change)}`}>
      {formatDollarChange(change)} ({formatPercentChange(percent)})
    </span>
  );
}
