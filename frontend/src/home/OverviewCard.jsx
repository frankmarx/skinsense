import React, { useState } from 'react';
import { PriceChange } from '../components/PriceChange';
import { RangeSelector } from '../components/RangeSelector';
import { useAsyncData } from '../hooks/useAsyncData';
import { formatDollars } from '../utils/format';
import { HomeCard } from './HomeCard';
import { loadOverview } from './homeSource';
import { ValueChart } from './ValueChart';

/** Total inventory value, its change over the chosen range, and a line graph. */
export function OverviewCard() {
  const source = useAsyncData(loadOverview);
  const [range, setRange] = useState('D');
  return (
    <HomeCard
      title="Overview"
      source={source}
      controls={<RangeSelector value={range} onChange={setRange} />}
    >
      {({ ranges }) => {
        const { end_value: total, change, change_pct: percent, points } = ranges[range];
        return (
          <>
            <div>
              <p className="muted">Total inventory value</p>
              <p className="overview-total">{formatDollars(total)}</p>
              <PriceChange change={change} percent={percent} />
            </div>
            <ValueChart key={range} points={points} />
          </>
        );
      }}
    </HomeCard>
  );
}
