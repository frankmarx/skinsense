import React from 'react';

/** Shows a float to 4 places, or nothing for items without one. */
const formatFloat = (value) => (value == null ? null : value.toFixed(4));

/**
 * One inventory item as a card: name, finish, phase, wear, variant tags, float
 * and paint seed, quantity, and whether it can be traded.
 *
 * `row` is one entry from joinWithItemMaster (inventoryModel.js).
 */
export function InventoryCard({ row }) {
  const floatText = formatFloat(row.float_value);
  return (
    <article className="card card--lift inventory-card">
      <header className="inventory-card__header">
        <span className="inventory-card__base">{row.finish ? row.baseItem : row.itemType}</span>
        {row.amount > 1 && <span className="inventory-card__amount">×{row.amount}</span>}
      </header>
      <h3 className="inventory-card__finish" title={row.market_hash_name}>
        {row.finish ?? row.baseItem}
      </h3>
      <div className="inventory-card__tags">
        {row.phase && <span className="inventory-tag">{row.phase}</span>}
        {row.wear && <span className="inventory-tag">{row.wear}</span>}
        {row.statTrak && <span className="inventory-tag inventory-tag--stattrak">StatTrak™</span>}
        {row.souvenir && <span className="inventory-tag inventory-tag--souvenir">Souvenir</span>}
        {row.itemType && <span className="inventory-tag inventory-tag--muted">{row.itemType}</span>}
      </div>
      <dl className="inventory-card__details">
        {floatText && (
          <>
            <dt>Float</dt>
            <dd>{floatText}</dd>
          </>
        )}
        {row.paint_seed != null && (
          <>
            <dt>Pattern</dt>
            <dd>{row.paint_seed}</dd>
          </>
        )}
        <dt>Trade</dt>
        <dd>{row.tradable ? 'Tradable' : 'Trade locked'}</dd>
      </dl>
      {!row.inItemMaster && (
        <p className="inventory-card__note">Not in item master yet, so no market data.</p>
      )}
    </article>
  );
}
