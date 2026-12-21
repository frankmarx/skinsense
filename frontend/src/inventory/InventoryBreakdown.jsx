import React, { useState } from 'react';
import { formatDollars } from '../utils/format';
import { treemapTiles } from './breakdownModel';

// Proportions of the area under the card's header. The layout stretches to
// the real size; this only decides which way tiles are cut.
const PLOT_WIDTH = 1.15;
const PLOT_HEIGHT = 1;

const percent = new Intl.NumberFormat('en-US', { style: 'percent', maximumFractionDigits: 1 });
const formatShare = (share) => (share > 0 && share < 0.001 ? 'under 0.1%' : percent.format(share));

/**
 * The inventory's value by item type as a treemap: bigger and stronger-colored
 * tiles are worth more. Clicking a tile selects its type; clicking it again
 * clears it.
 *
 * `types` comes from valueByType (breakdownModel.js). `selectedType` is a
 * type or null, and `onSelect` gets the new one.
 */
export function InventoryBreakdown({ types, selectedType, onSelect }) {
  const [hoveredType, setHoveredType] = useState(null);
  const total = types.reduce((sum, entry) => sum + entry.value, 0);
  const maxShare = Math.max(...types.map((entry) => entry.share)) || 1;
  const described = types.find((entry) => entry.type === (hoveredType ?? selectedType));

  return (
    <section className="breakdown" aria-label="Inventory breakdown by item type">
      <header className="breakdown__header">
        <h3>Breakdown</h3>
        <p className="muted">
          {described
            ? `${described.type}: ${formatDollars(described.value)} (${formatShare(described.share)})`
            : `Total: ${formatDollars(total)}`}
        </p>
      </header>
      <div className="breakdown__plot" onPointerLeave={() => setHoveredType(null)}>
        {treemapTiles(types, PLOT_WIDTH, PLOT_HEIGHT).map((tile) => {
          const selected = tile.type === selectedType;
          return (
            <button
              key={tile.type}
              type="button"
              className={`breakdown__tile${selectedType && !selected ? ' is-dimmed' : ''}`}
              style={{
                left: `${tile.left}%`,
                top: `${tile.top}%`,
                width: `${tile.width}%`,
                height: `${tile.height}%`,
                '--strength': `${(tile.share / maxShare) * 100}%`,
              }}
              aria-pressed={selected}
              aria-label={`${tile.type}, ${formatDollars(tile.value)}, ${formatShare(tile.share)}`}
              onClick={() => onSelect(selected ? null : tile.type)}
              onPointerEnter={() => setHoveredType(tile.type)}
              onFocus={() => setHoveredType(tile.type)}
              onBlur={() => setHoveredType(null)}
            >
              <span className="breakdown__label">
                <span className="breakdown__type">{tile.type}</span>
                <span className="breakdown__share">{formatShare(tile.share)}</span>
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
