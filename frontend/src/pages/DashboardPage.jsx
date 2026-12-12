import React from 'react';

const priceFormat = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });

// "AK-47 | Redline (Field-Tested)" → { weapon, skin, wear }. Names that don't
// follow the pattern (stickers, cases) come back as the skin alone.
const parseName = (name = '') => {
  const match = name.match(/^(.+?) \| (.+?)(?: \(([^)]+)\))?$/);
  if (!match) return { weapon: null, skin: name, wear: null };
  return { weapon: match[1], skin: match[2], wear: match[3] ?? null };
};

const formatPrice = (value) => {
  const number = Number(value);
  return Number.isFinite(number) ? priceFormat.format(number) : '—';
};

export const PriceGrid = ({ prices, loading, error, fetchPrices, searchQuery, setSearchQuery }) => (
  <main className="page">
    <header className="page-header">
      <div>
        <span className="eyebrow">Market overview</span>
        <h2>CS2 Price Aggregator</h2>
      </div>
      <div className="toolbar">
        <input
          type="search"
          className="input"
          placeholder="Search skins"
          aria-label="Search skins"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
        />
        <button type="button" className="btn btn-primary" onClick={fetchPrices} disabled={loading}>
          Refresh
        </button>
      </div>
    </header>
    {error && <p role="alert" className="error-text" style={{ marginBottom: '16px' }}>Couldn't load prices: {error}</p>}
    {loading ? (
      <p className="muted">Loading prices…</p>
    ) : (
      <div className="card-grid">
        {prices.map((item, index) => {
          const { weapon, skin, wear } = parseName(item.market_hash_name);
          return (
            <article key={index} className="price-card">
              <div>
                {weapon && <div className="price-card-weapon">{weapon}</div>}
                <h3 className="price-card-name">{skin}</h3>
                {wear && <div className="price-card-wear">{wear}</div>}
              </div>
              <div className="price-card-price">{formatPrice(item.price)}</div>
            </article>
          );
        })}
      </div>
    )}
  </main>
);
