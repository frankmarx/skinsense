import React from 'react';
import { useAsyncData } from '../hooks/useAsyncData';
import { formatDollars, formatItemName } from '../utils/format';
import { HomeCard } from './HomeCard';
import { loadBestMarkets } from './homeSource';

/** For the user's most valuable items, the marketplace with the highest going price. */
export function BestMarketsCard() {
  const source = useAsyncData(loadBestMarkets);
  return (
    <HomeCard title="Best place to sell" source={source}>
      {({ items }) => (
        <>
          <p className="muted">Cheapest current listing on each marketplace, before fees.</p>
          <ul className="home-list">
            {items.map((item) => (
              <BestMarketItem key={formatItemName(item)} item={item} />
            ))}
          </ul>
        </>
      )}
    </HomeCard>
  );
}

function BestMarketItem({ item }) {
  const [best, ...others] = [...item.offers].sort((a, b) => b.lowest_price - a.lowest_price);
  return (
    <li>
      <p className="home-list__name">{formatItemName(item)}</p>
      <p className="home-list__row best-market">
        <span>{best.marketplace}</span>
        <span>{formatDollars(best.lowest_price)}</span>
      </p>
      {others.map((offer) => (
        <p key={offer.marketplace} className="home-list__row muted">
          <span>{offer.marketplace}</span>
          <span>
            {formatDollars(offer.lowest_price)} ({formatDollars(best.lowest_price - offer.lowest_price)} less)
          </span>
        </p>
      ))}
    </li>
  );
}
