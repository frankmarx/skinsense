import React from 'react';

/** Full-width primary button that shows busyLabel while a request runs. */
export function SubmitButton({ busy, busyLabel, disabled, children }) {
  return (
    <button type="submit" className="btn btn-primary form-submit" disabled={busy || disabled}>
      {busy ? busyLabel : children}
    </button>
  );
}
