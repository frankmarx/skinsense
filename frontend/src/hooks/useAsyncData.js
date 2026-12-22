import { useEffect, useState } from 'react';

/**
 * Runs the async function `load` and returns { data, loading, error }; `data`
 * is null until it resolves. Runs again when it's given a different `load`, so
 * pass a stable one: defined outside the component, or from useCallback.
 */
export function useAsyncData(load) {
  // Each result remembers its `load`, so a new one counts as loading right away.
  const [result, setResult] = useState({ load: null, data: null, error: null });

  useEffect(() => {
    let cancelled = false;
    load()
      .then((data) => !cancelled && setResult({ load, data, error: null }))
      .catch((err) => !cancelled && setResult({ load, data: null, error: err.message }));
    return () => {
      cancelled = true;
    };
  }, [load]);

  if (result.load !== load) return { data: null, loading: true, error: null };
  return { data: result.data, loading: false, error: result.error };
}
