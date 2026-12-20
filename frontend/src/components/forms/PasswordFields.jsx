import React from 'react';
import { TextField } from './TextField';

/**
 * New password + confirm, with the Cognito rules hint and a "don't match"
 * warning. Used by sign-up, forgot password and the first-login password
 * change. idPrefix keeps the input ids unique. onChange gets
 * { password } or { confirm }.
 */
export function PasswordFields({ idPrefix, password, confirm, onChange }) {
  const mismatch = confirm !== '' && password !== confirm;
  return (
    <>
      <TextField
        id={`${idPrefix}-password`}
        label="New password"
        type="password"
        value={password}
        onChange={(value) => onChange({ password: value })}
        autoComplete="new-password"
        minLength={8}
        required
        hint="8+ characters with upper and lower case, a number and a symbol."
      />
      <TextField
        id={`${idPrefix}-confirm`}
        label="Confirm password"
        type="password"
        value={confirm}
        onChange={(value) => onChange({ confirm: value })}
        autoComplete="new-password"
        required
      >
        {mismatch && <p className="field-hint error-text">Passwords don't match.</p>}
      </TextField>
    </>
  );
}
