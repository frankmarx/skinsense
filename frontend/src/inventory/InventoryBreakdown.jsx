import React, { useState } from 'react';
import { formatDollars } from '../utils/format';
import { splitSmallest, treemapLayout } from './breakdownModel';

// Proportions of the area under the card's header. The layout stretches to
// the real size; this only decides which way tiles are cut.
const PLOT_WIDTH = 1.15;
const PLOT_HEIGHT = 1;

const percent = new Intl.NumberFormat('en-US', { style: 'percent', maximumFractionDigits: 1 });
const formatShare = (share) => (share > 0 && share < 0.001 ? 'under 0.1%' : percent.format(share));

/** Value and share of several tiles together. */
const sumTiles = (tiles) => ({
  value: tiles.reduce((sum, tile) => sum + tile.value, 0),
  share: tiles.reduce((sum, tile) => sum + tile.share, 0),
});

/**
 * What a tile is called: its own label, and above it the levels between the
 * item type and it, since both an AK-47 and an AWP can be an "Asiimov".
 */
const tileNames = ({ path }) => ({
  name: path[path.length - 1],
  context: path.slice(1, -1).join(' '),
});

/** The tiles to draw: the cheapest ones, if there are too many, become one that can't be clicked. */
function drawnTiles(tiles) {
  const { shown, rest } = splitSmallest(tiles);
  const drawn = shown.map((tile) => ({ ...tile, ...tileNames(tile) }));
  if (rest.length === 0) return drawn;
  return [
    ...drawn,
    { id: null, name: `${rest.length} more`, context: '', checked: rest.some((tile) => tile.checked), ...sumTiles(rest) },
  ];
}

/**
 * The inventory's value as a treemap: bigger and stronger-colored tiles are
 * worth more. While filters are on, tiles that aren't checked are dimmed.
 *
 * `title` and `tiles` come from breakdownTitle and breakdownTiles (breakdownModel.js). `onToggle` gets the
 * ID of a clicked tile, the same as clicking its checkbox in the filter tree.
 */
export function InventoryBreakdown({ title, tiles, onToggle }) {
  const [hoveredName, setHoveredName] = useState(null);
  const drawn = drawnTiles(tiles);
  const boxes = treemapLayout(drawn.map((tile) => tile.value), PLOT_WIDTH, PLOT_HEIGHT);
  const maxValue = Math.max(...drawn.map((tile) => tile.value)) || 1;
  const checkedTiles = tiles.filter((tile) => tile.checked);
  const fullName = (tile) => [tile.context, tile.name].filter(Boolean).join(' ');
  const hovered = drawn.find((tile) => fullName(tile) === hoveredName);

  const describe = (name, { value, share }) => `${name}: ${formatDollars(value)} (${formatShare(share)})`;
  const summary = () => {
    if (hovered) return describe(hoveredName, hovered);
    if (checkedTiles.length > 0) return describe('Selected', sumTiles(checkedTiles));
    return `Total: ${formatDollars(sumTiles(tiles).value)}`;
  };

  return (
    <section className="breakdown" aria-label="Inventory breakdown">
      <header className="breakdown__header">
        <h3>{title}</h3>
        <p className="muted">{summary()}</p>
      </header>
      <div className="breakdown__plot" onPointerLeave={() => setHoveredName(null)}>
        {drawn.map((tile, index) => {
          const box = boxes[index];
          return (
            <button
              key={tile.id ?? 'rest'}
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
              onPointerEnter={() => setHoveredName(fullName(tile))}
              onFocus={() => setHoveredName(fullName(tile))}
              onBlur={() => setHoveredName(null)}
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
