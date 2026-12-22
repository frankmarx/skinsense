import React from 'react';

/**
 * The app's loading spinner: a spinning karambit. `size` is its width and
 * height in pixels. `label` says what's loading, for screen readers; leave it
 * out when another spinner on the page already does.
 */
export function Spinner({ size = 48, label }) {
  const a11y = label ? { role: 'status', 'aria-label': label } : { 'aria-hidden': true };
  return (
    <span className="spinner" style={{ width: size, height: size }} {...a11y}>
      <svg viewBox="0 0 100 100" aria-hidden="true">
        <path className="spinner__edge" d="M27 47C14 60 11 77 22 88C36 100 64 97 88 80C66 84 46 81 41 69C38 62 41 57 45 53Z" />
        <path className="spinner__spine" d="M27 47C14 60 11 77 22 88C36 100 64 97 88 80C62 91 38 90 29 79C22 70 26 59 34 50Z" />
        <path className="spinner__handle" d="M27 45C36 31 50 20 65 14.5L71 30C69 34 68 36 67 36C66 42 62 45 57 45C56 50 52 54 46 55Z" />
        <circle className="spinner__ring" cx="78" cy="19" r="12" />
        <path className="spinner__trim" d="M21 47L28 40L50 54L45 61Z" />
        <circle className="spinner__trim" cx="46" cy="37" r="2.8" />
        <circle className="spinner__trim" cx="59" cy="27" r="2.8" />
      </svg>
    </span>
  );
}

/** A spinner in the middle of whatever space it's given. Takes the same props. */
export function CenteredSpinner(props) {
  return (
    <div className="spinner-center">
      <Spinner {...props} />
    </div>
  );
}
