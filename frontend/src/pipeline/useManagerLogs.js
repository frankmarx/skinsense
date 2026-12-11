import { useEffect, useRef, useState } from 'react';
import { authFetch } from '../api/authFetch';

/** How often a Running (or Queued) manager's logs are polled. */
export const LOG_POLL_INTERVAL_MS = 3000;

/** Most lines kept in memory; older ones are dropped first. */
export const MAX_KEPT_LOG_LINES = 5000;

const ACTIVE = new Set(['Running', 'Queued']);

const INITIAL = { lines: [], dropped: 0, status: null, error: null, loading: true };

/**
 * Tails one manager's CloudWatch logs through GET /logs/managers/{id}.
 *
 * While the manager is Queued or Running it polls every
 * LOG_POLL_INTERVAL_MS, sending back the previous response's `next_token`
 * so each poll returns only new lines. Once the manager has finished it
 * keeps reading until a response has no lines (a long run comes back in
 * pages), then stops. `onFinished` fires once when a Running/Queued
 * manager finishes, so the page can refresh its statuses.
 *
 * Returns { lines: [{timestamp, message}], dropped, status, error,
 * loading }. `dropped` counts old lines trimmed past
 * MAX_KEPT_LOG_LINES. Does nothing while `enabled` is false.
 */
export function useManagerLogs(managerId, { enabled = true, onFinished } = {}) {
  const [state, setState] = useState(INITIAL);
  // Latest callback without restarting the polling loop.
  const onFinishedRef = useRef(onFinished);
  onFinishedRef.current = onFinished;

  useEffect(() => {
    if (!enabled || !managerId) return undefined;
    let cancelled = false;
    let timer = null;
    let token = null;
    let wasActive = false;

    setState(INITIAL);

    const poll = async () => {
      try {
        const query = token ? `?next_token=${encodeURIComponent(token)}` : '';
        const body = await authFetch(`/logs/managers/${encodeURIComponent(managerId)}${query}`);
        if (cancelled) return;
        token = body.next_token ?? token;
        const newLines = body.lines ?? [];
        setState((prev) => {
          const all = prev.lines.concat(newLines);
          const overflow = Math.max(0, all.length - MAX_KEPT_LOG_LINES);
          return {
            lines: overflow ? all.slice(overflow) : all,
            dropped: prev.dropped + overflow,
            status: body.status,
            error: null,
            loading: false,
          };
        });

        const active = ACTIVE.has(body.status);
        if (active) {
          wasActive = true;
          timer = setTimeout(poll, LOG_POLL_INTERVAL_MS);
          return;
        }
        if (wasActive) {
          wasActive = false;
          onFinishedRef.current?.(body.status);
        }
        // Finished: read the remaining pages, then stop.
        if (newLines.length > 0) timer = setTimeout(poll, 0);
      } catch (err) {
        if (cancelled) return;
        setState((prev) => ({ ...prev, error: err.message, loading: false }));
        // Keep a live tail going through a transient failure; an auth or
        // bad-request error won't fix itself.
        const retryable = err.status === 0 || err.status >= 500;
        if (retryable && wasActive) timer = setTimeout(poll, LOG_POLL_INTERVAL_MS * 2);
      }
    };

    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [managerId, enabled]);

  return state;
}
