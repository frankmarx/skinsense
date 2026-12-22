import React, { useState } from 'react';
import { formatDollars } from '../utils/format';
import { drawnTiles, sumTiles } from './breakdownModel';
import { treemapLayout } from './treemapLayout';

// Proportions of the area under the card's header. The layout stretches to
// the real size; this only decides which way tiles are cut.
const PLOT_WIDTH = 1.15;
const PLOT_HEIGHT = 1;

const percent = new Intl.NumberFormat('en-US', { style: 'percent', maximumFractionDigits: 1 });
const formatShare = (share) => (share > 0 && share < 0.001 ? '<0.1%' : percent.format(share));

const CloseIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" aria-hidden="true">
    <path d="M7 7l10 10M17 7L7 17" />
  </svg>
);

const tileKey = (tile) => tile.id ?? 'rest';
const fullName = (tile) => [tile.context, tile.name].filter(Boolean).join(' ');

/**
 * The inventory's value as a treemap: bigger and stronger-colored tiles are
 * worth more. While filters are on, tiles that aren't checked are dimmed.
 *
 * `title` and `tiles` come from breakdownTitle and breakdownTiles
 * (breakdownModel.js). `onToggle` gets the ID of a clicked tile, the same as
 * clicking its checkbox in the filter tree. `onClose` hides the breakdown.
 */
export function InventoryBreakdown({ title, tiles, onToggle, onClose }) {
  const [hoveredKey, setHoveredKey] = useState(null);
  const drawn = drawnTiles(tiles);
  const boxes = treemapLayout(drawn.map((tile) => tile.value), PLOT_WIDTH, PLOT_HEIGHT);
  const maxValue = Math.max(...drawn.map((tile) => tile.value)) || 1;
  const checkedTiles = tiles.filter((tile) => tile.checked);
  const hovered = drawn.find((tile) => tileKey(tile) === hoveredKey);

  const describe = (name, { value, share }) => `${name}: ${formatDollars(value)} (${formatShare(share)})`;
  const summary = () => {
    if (hovered) return describe(fullName(hovered), hovered);
    if (checkedTiles.length > 0) return describe('Selected', sumTiles(checkedTiles));
    return `Total: ${formatDollars(sumTiles(tiles).value)}`;
  };

  return (
    <section className="card card--lift breakdown" aria-label="Inventory breakdown">
      <button type="button" className="breakdown__close" aria-label="Hide breakdown" onClick={onClose}>
        <CloseIcon />
      </button>
      <header className="breakdown__header">
        <h3>{title}</h3>
        <p className="muted">{summary()}</p>
      </header>
      <div className="breakdown__plot" onPointerLeave={() => setHoveredKey(null)}>
        {drawn.map((tile, index) => {
          const box = boxes[index];
          return (
            <button
              key={tileKey(tile)}
              type="button"
              className={`breakdown__tile${checkedTiles.length > 0 && !tile.checked ? ' is-dimmed' : ''}`}
              style={{
                left: `${box.left}%`,
                top: `${box.top}%`,
                width: `${box.width}%`,
                height: `${box.height}%`,
                '--strength': `${(tile.value / maxValue) * 100}%`,
              }}
              aria-pressed={tile.id ? tile.checked : undefined}
              aria-disabled={tile.id ? undefined : true}
              aria-label={`${fullName(tile)}, ${formatDollars(tile.value)}, ${formatShare(tile.share)}`}
              onClick={() => tile.id && onToggle(tile.id)}
              onPointerEnter={() => setHoveredKey(tileKey(tile))}
              onFocus={() => setHoveredKey(tileKey(tile))}
              onBlur={() => setHoveredKey(null)}
            >
              <span className="breakdown__label">
                {tile.context && <span className="breakdown__context">{tile.context}</span>}
                <span className="breakdown__name">{tile.name}</span>
                <span className="breakdown__share">{formatShare(tile.share)}</span>
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
