import React, { useState } from 'react';
import { PriceChange } from '../components/PriceChange';
import { RangeSelector } from '../components/RangeSelector';
import { useAsyncData } from '../hooks/useAsyncData';
import { formatDay, formatDollars, formatItemName } from '../utils/format';
import { HomeCard } from './HomeCard';
import { loadBigMovers } from './homeSource';

/** The items whose price rose and fell most, in dollars, over the chosen range. */
export function BigMoversCard() {
  const source = useAsyncData(loadBigMovers);
  const [range, setRange] = useState('D');
  return (
    <HomeCard
      title="Big Movers"
      source={source}
      controls={<RangeSelector value={range} onChange={setRange} />}
    >
      {({ ranges }) => {
        const { start_day: startDay, end_day: endDay, up, down } = ranges[range];
        return (
          <>
            <p className="muted">{formatDay(startDay)} to {formatDay(endDay)}</p>
            <MoverList title="Up" movers={up} emptyText="Nothing went up." />
            <MoverList title="Down" movers={down} emptyText="Nothing went down." />
          </>
        );
      }}
    </HomeCard>
  );
}

function MoverList({ title, movers, emptyText }) {
  return (
    <div>
      <h4 className="home-card__label">{title}</h4>
      {movers.length === 0 && <p className="muted">{emptyText}</p>}
      <ul className="home-list">
        {movers.map((mover) => (
          <li key={formatItemName(mover)}>
            <p className="home-list__name">{formatItemName(mover)}</p>
            <p className="home-list__row">
              <span className="muted">
                {formatDollars(mover.start_price)} to {formatDollars(mover.end_price)}
              </span>
              <PriceChange change={mover.change} percent={mover.change_pct} />
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
