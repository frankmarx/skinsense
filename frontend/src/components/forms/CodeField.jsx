import React from 'react';
import { TextField } from './TextField';

/** The 6-digit code Cognito emails, for sign-up and password reset. */
export function CodeField({ id, value, onChange }) {
  return (
    <TextField
      id={id}
      label="Verification code"
      value={value}
      onChange={(code) => onChange(code.replace(/\D/g, '').slice(0, 6))}
      inputMode="numeric"
      autoComplete="one-time-code"
      pattern="[0-9]{6}"
      required
    />
  );
}
