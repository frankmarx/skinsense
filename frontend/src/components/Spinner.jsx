import React from 'react';

/**
 * A karambit's silhouette. 0,0 is the middle of its finger ring and the tip of
 * the blade is 49 away, so in this box it spins around the ring and always fits.
 */
const VIEW_BOX = '-50 -50 100 100';
const KARAMBIT =
  'M-44.6 -20.2L-44.7 -20.0L-43.1 -20.9L-42.0 -21.4L-40.3 -21.9L-38.7 -22.2L-36.5 -22.5L-34.2 -22.5L-32.7 -22.3L-30.4 -21.9L-28.7 -21.4L-26.4 -20.5L-24.7 -19.6L-22.2 -17.9L-20.7 -16.7L-19.8 -15.6L-19.8 -15.1L-19.6 -14.7L-19.1 -14.2L-18.6 -13.7L-18.3 -13.7L-17.5 -14.5L-17.0 -14.9L-16.5 -15.2L-15.7 -15.5L-13.8 -15.4L-12.8 -15.0L-12.0 -14.3L-11.6 -13.7L-11.2 -12.6L-11.2 -11.8L-11.1 -11.4L-10.9 -11.3L-10.3 -11.3L-9.6 -11.1L-8.9 -10.7L-8.5 -10.3L-7.7 -9.4L-7.2 -8.6L-7.0 -7.9L-7.0 -7.3L-6.9 -6.7L-6.7 -6.6L-5.3 -5.9L-4.5 -5.1L-4.1 -4.1L-4.1 -3.0L-4.1 -2.7L-4.3 -2.4L-4.6 -1.5L-4.6 0.6L-4.4 1.4L-4.1 2.2L-3.7 2.8L-2.8 3.6L-2.1 4.1L-1.2 4.5L0.0 4.7L0.8 4.7L2.7 4.4L4.1 4.9L4.3 4.9L4.4 4.8L4.5 3.7L4.4 3.4L4.6 1.6L5.2 -1.0L5.2 -1.5L5.4 -1.9L5.5 -2.7L5.5 -3.2L5.4 -3.5L4.9 -3.9L4.9 -4.5L4.7 -4.8L4.3 -5.2L4.3 -5.6L4.1 -6.0L3.8 -6.3L3.4 -6.5L3.5 -7.0L3.0 -7.6L2.7 -7.8L2.7 -8.2L2.5 -8.5L2.0 -9.0L1.9 -9.4L1.6 -9.8L1.5 -10.3L-0.7 -13.3L-1.6 -14.5L-3.3 -16.3L-5.3 -18.1L-6.6 -19.0L-7.5 -19.0L-8.4 -19.5L-8.8 -19.4L-9.0 -19.6L-9.2 -19.7L-9.5 -19.9L-9.8 -20.0L-10.1 -20.2L-10.4 -20.3L-10.7 -20.6L-10.9 -20.6L-11.7 -21.3L-11.9 -21.3L-12.2 -21.7L-12.5 -21.8L-12.5 -22.1L-12.9 -22.4L-13.8 -23.8L-13.8 -24.1L-14.1 -24.5L-15.4 -25.3L-15.6 -25.4L-16.1 -25.2L-16.4 -24.9L-16.5 -24.9L-18.2 -25.8L-18.7 -25.9L-21.0 -26.8L-23.1 -27.4L-25.8 -27.8L-28.4 -27.9L-28.7 -27.9L-29.9 -27.9L-31.9 -27.6L-33.9 -27.2L-35.5 -26.7L-37.0 -26.1L-39.0 -25.1L-40.9 -23.9L-42.5 -22.6L-43.9 -21.2L-43.9 -20.9L-44.2 -20.7ZM2.0 -2.8L2.7 -2.3L3.1 -2.0L3.4 -1.2L3.5 -0.6L3.4 0.2L3.3 0.8L3.0 1.3L2.5 2.0L2.0 2.4L1.5 2.7L0.8 3.0L0.3 3.1L0.1 3.2L-0.6 3.2L-1.5 2.9L-2.2 2.6L-2.7 2.2L-3.2 1.6L-3.3 1.3L-3.4 0.8L-3.5 0.7L-3.4 -0.0L-3.3 -0.7L-3.0 -1.2L-2.7 -1.7L-2.0 -2.4L-1.4 -2.8L-0.6 -3.1L-0.4 -3.1L0.0 -3.2L0.9 -3.1L1.5 -3.0Z';

/**
 * The app's loading spinner: a karambit spinning around its finger ring.
 * `size` is the width and height in pixels of the circle the blade sweeps; the
 * knife is about half that. `label` says what's loading, for screen readers;
 * leave it out when another spinner on the page already does.
 */
export function Spinner({ size = 96, label }) {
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
