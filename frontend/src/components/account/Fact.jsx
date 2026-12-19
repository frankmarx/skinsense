import React from 'react';

/** One label/value row in a .account-facts list. Renders nothing when the value is empty. */
export function Fact({ label, children }) {
  if (children === null || children === undefined || children === '' || children === false) return null;
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  );
}
