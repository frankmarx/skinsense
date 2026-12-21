import React from 'react';

/** An on/off switch. `labelledBy` is the id of the text that names it. */
export function ToggleSwitch({ checked, onChange, disabled = false, labelledBy }) {
  return (
    <button
      type="button"
      role="switch"
      className="switch"
      aria-checked={checked}
      aria-labelledby={labelledBy}
      disabled={disabled}
      onClick={() => onChange(!checked)}
    >
      <span className="switch-knob" />
    </button>
  );
}
