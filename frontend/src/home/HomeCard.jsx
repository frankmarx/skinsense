import React from 'react';

/**
 * The frame every home card shares: title, optional `controls` beside it,
 * and the loading and error text. `source` is a useAsyncData result, and
 * `children` is a function that renders the body from its loaded data.
 */
export function HomeCard({ title, controls, source, children }) {
  const { data, loading, error } = source;
  return (
    <section className="card home-card">
      <header className="home-card__header">
        <h3>{title}</h3>
        {controls}
      </header>
      {loading && <p className="muted">Loading…</p>}
      {error && <p className="error-text" role="alert">Couldn't load this card: {error}</p>}
      {data && children(data)}
    </section>
  );
}
