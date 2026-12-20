import React from 'react';

/** The error and notice lines under a form. Renders nothing when both are empty. */
export function FormMessage({ error, notice }) {
  return (
    <>
      {error && (
        <p className="form-message error-text" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="form-message" role="status">
          {notice}
        </p>
      )}
    </>
  );
}
