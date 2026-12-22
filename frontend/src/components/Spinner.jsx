import React from 'react';

/** A karambit's silhouette: blade, guard, finger grooves and ring. */
const KARAMBIT =
  'M96.3 41.8C94.6 47.0 93.7 52.8 91.3 57.3C89.0 61.7 85.4 65.5 82.1 68.5C78.7 71.5 74.8 73.6 71.2 75.3C67.6 76.9 63.1 77.9 60.3 78.4C57.6 78.9 56.4 78.4 54.5 78.4L50.6 72.8C49.5 75.7 48.6 79.7 47.2 81.5C45.8 83.3 43.7 83.9 42.2 83.8C40.7 83.6 39.1 82.0 38.2 80.7C37.3 79.4 37.8 76.5 36.8 75.8C35.9 75.2 34.0 76.8 32.6 76.7C31.2 76.7 29.5 76.4 28.5 75.6C27.6 74.8 27.1 73.3 26.9 72.0C26.7 70.7 28.0 68.5 27.4 67.7C26.7 66.8 24.1 67.3 23.0 66.9C21.8 66.5 20.8 66.1 20.4 65.1C19.9 64.1 20.5 62.2 20.5 60.7A10.3 10.3 0 0 0 8.3 44.3L1.8 45.0L3.2 54.1A47 47 0 0 0 50.0 97.0L50.5 98.4A48.4 48.4 0 0 0 59.4 97.5L60.6 95.8A47 47 0 0 0 96.3 41.8ZM6.9 53.2a6.5 6.5 0 1 0 13.1 0a6.5 6.5 0 1 0 -13.1 0Z';

/** Centered on the finger ring, so the knife spins around it, with room for the blade all the way round. */
const VIEW_BOX = '-71.6 -31.8 170 170';

/**
 * The app's loading spinner: a karambit spinning around its finger ring.
 * `size` is the width and height in pixels of the circle the blade sweeps; the
 * knife is about half that. `label` says what's loading, for screen readers;
 * leave it out when another spinner on the page already does.
 */
export function Spinner({ size = 80, label }) {
  const a11y = label ? { role: 'status', 'aria-label': label } : { 'aria-hidden': true };
  return (
    <span className="spinner" style={{ width: size, height: size }} {...a11y}>
      <svg viewBox={VIEW_BOX} aria-hidden="true">
        <path fillRule="evenodd" d={KARAMBIT} />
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
