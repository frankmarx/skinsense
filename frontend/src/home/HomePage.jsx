import React from 'react';
import { BestMarketsCard } from './BestMarketsCard';
import { BigMoversCard } from './BigMoversCard';
import { OverviewCard } from './OverviewCard';
import './home.css';

/** /home: at-a-glance cards about the signed-in user's inventory. */
export function HomePage() {
  return (
    <main className="page">
      <header className="page-header">
        <div>
          <span className="eyebrow">Home</span>
          <h2>At a glance</h2>
          <p className="muted">Showing sample data for now.</p>
        </div>
      </header>
      <div className="home-grid">
        <OverviewCard />
        <BigMoversCard />
        <BestMarketsCard />
      </div>
    </main>
  );
}
