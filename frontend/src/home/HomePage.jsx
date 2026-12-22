import React from 'react';
import { PageHeader } from '../components/PageHeader';
import { BestMarketsCard } from './BestMarketsCard';
import { BigMoversCard } from './BigMoversCard';
import { OverviewCard } from './OverviewCard';
import './home.css';

/** /home: at-a-glance cards about the signed-in user's inventory. */
export function HomePage() {
  return (
    <main className="page">
      <PageHeader eyebrow="Home" title="At a glance">Showing sample data for now.</PageHeader>
      <div className="home-grid">
        <OverviewCard />
        <BigMoversCard />
        <BestMarketsCard />
      </div>
    </main>
  );
}
