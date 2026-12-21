import React from 'react';

const RANGES = [
  { key: 'D', label: 'Day' },
  { key: 'W', label: 'Week' },
  { key: 'M', label: 'Month' },
  { key: 'Y', label: 'Year' },
];

/** D W M Y buttons. `value` is the chosen key; `onChange` gets the new one. */
export function RangeSelector({ value, onChange }) {
  return (
    <div className="range-selector" role="group" aria-label="Time range">
      {RANGES.map(({ key, label }) => (
        <button
          key={key}
          type="button"
          className={`btn btn-secondary btn-icon${key === value ? ' is-active' : ''}`}
          aria-label={label}
          aria-pressed={key === value}
          onClick={() => onChange(key)}
        >
          {key}
        </button>
      ))}
    </div>
  );
}
