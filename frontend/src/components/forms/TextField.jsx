import React from 'react';

/**
 * Label + input. Extra props (type, autoComplete, required, ...) go straight
 * to the <input>. onChange gets the new value, not the event. `hint` shows
 * under the input; `children` render under that.
 */
export function TextField({ id, label, value, onChange, hint, children, ...inputProps }) {
  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>
        {label}
      </label>
      <input
        id={id}
        className="input"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        {...inputProps}
      />
      {hint && <p className="field-hint">{hint}</p>}
      {children}
    </div>
  );
}
