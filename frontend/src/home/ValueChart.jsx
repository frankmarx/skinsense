import React, { useState } from 'react';
import { formatDay, formatDollars, formatFullDay } from '../utils/format';
import { labeledIndexes, niceTicks } from './chartModel';

const wholeDollars = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
});

/**
 * Line graph of { day, value } points, evenly spaced. Pointing at it (or
 * using the arrow keys) shows the nearest point's date and value. Positions
 * are percentages, so it stretches to its container without measuring it.
 */
export function ValueChart({ points }) {
  const [activeIndex, setActiveIndex] = useState(null);
  const lastIndex = points.length - 1;
  const ticks = niceTicks(points.map((point) => point.value));
  const axisMin = ticks[0];
  const axisMax = ticks[ticks.length - 1];
  // Steps under a dollar need cents, or neighboring ticks would read the same.
  const formatTick = ticks[1] - ticks[0] >= 1 ? wholeDollars.format : formatDollars;
  const x = (index) => (lastIndex ? (index / lastIndex) * 100 : 50);
  const y = (value) => ((axisMax - value) / (axisMax - axisMin)) * 100;

  const onPointerMove = (event) => {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    const index = Math.round(((event.clientX - left) / width) * lastIndex);
    setActiveIndex(Math.min(Math.max(index, 0), lastIndex));
  };
  const onKeyDown = (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    setActiveIndex((index) => Math.min(Math.max((index ?? lastIndex) + step, 0), lastIndex));
  };

  // A graph that crosses into another year needs the year on its dates, and
  // those are too long for a middle label on a phone.
  const sameYear = points[0].day.slice(0, 4) === points[lastIndex].day.slice(0, 4);
  const formatAxisDay = sameYear ? formatDay : formatFullDay;
  const labeled = sameYear ? labeledIndexes(points.length) : [0, lastIndex];

  const active = activeIndex == null ? null : points[activeIndex];
  // With only two points, both get a marker; longer lines mark just the latest.
  const marked = lastIndex <= 1 ? points.map((_, index) => index) : [lastIndex];

  return (
    <div className="value-chart">
      <div className="value-chart__y-axis" aria-hidden="true">
        {ticks.map((tick) => (
          <span key={tick} style={{ top: `${y(tick)}%` }}>{formatTick(tick)}</span>
        ))}
      </div>
      <div
        className="value-chart__plot"
        role="group"
        tabIndex={0}
        aria-label={`Line graph from ${formatFullDay(points[0].day)} to ${formatFullDay(points[lastIndex].day)}. Use the left and right arrow keys to read each point.`}
        onPointerMove={onPointerMove}
        onPointerDown={onPointerMove}
        onPointerLeave={() => setActiveIndex(null)}
        onKeyDown={onKeyDown}
        onBlur={() => setActiveIndex(null)}
      >
        {ticks.map((tick) => (
          <span key={tick} className="value-chart__gridline" style={{ top: `${y(tick)}%` }} />
        ))}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <polyline points={points.map((point, index) => `${x(index)},${y(point.value)}`).join(' ')} />
        </svg>
        {active && <span className="value-chart__crosshair" style={{ left: `${x(activeIndex)}%` }} />}
        {(active ? [activeIndex] : marked).map((index) => (
          <span
            key={index}
            className="value-chart__marker"
            style={{ left: `${x(index)}%`, top: `${y(points[index].value)}%` }}
          />
        ))}
        {active && (
          <div
            className="value-chart__tooltip"
            role="status"
            // Slides from left-aligned to right-aligned so it never leaves the plot.
            style={{ left: `${x(activeIndex)}%`, transform: `translateX(-${x(activeIndex)}%)` }}
          >
            <strong>{formatDollars(active.value)}</strong>
            <span>{formatFullDay(active.day)}</span>
          </div>
        )}
      </div>
      <div className="value-chart__x-axis" aria-hidden="true">
        {labeled.map((index) => (
          <span
            key={index}
            style={{ left: `${x(index)}%`, transform: `translateX(-${x(index)}%)` }}
          >
            {formatAxisDay(points[index].day)}
          </span>
        ))}
      </div>
    </div>
  );
}
