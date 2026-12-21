import { useEffect, useState } from 'react';

/**
 * Runs the async function `load` once on mount and returns
 * { data, loading, error }; `data` is null until it resolves. `load` must be
 * a stable reference (defined outside the component).
 */
export function useAsyncData(load) {
  const [state, setState] = useState({ data: null, loading: true, error: null });

  useEffect(() => {
    let cancelled = false;
    load()
      .then((data) => !cancelled && setState({ data, loading: false, error: null }))
      .catch((err) => !cancelled && setState({ data: null, loading: false, error: err.message }));
    return () => {
      cancelled = true;
    };
  }, [load]);

  return state;
}
