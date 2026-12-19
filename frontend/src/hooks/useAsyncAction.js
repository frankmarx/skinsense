import { useState } from 'react';

/**
 * Busy / error / notice state for forms that call Cognito or the API.
 * run(task) clears old messages, sets busy while task runs, and shows the
 * error's message if it throws.
 */
export function useAsyncAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function run(task) {
    setError('');
    setNotice('');
    setBusy(true);
    try {
      await task();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return { busy, error, notice, setError, setNotice, run };
}
