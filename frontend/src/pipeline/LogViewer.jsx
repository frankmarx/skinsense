import React, { useEffect, useRef } from 'react';

// How close to the bottom (px) still counts as "following" the tail.
const FOLLOW_THRESHOLD_PX = 40;

const formatLogTime = (ms) => new Date(ms).toLocaleTimeString([], { hour12: false });

/**
 * A scrollable, monospace list of log lines ({timestamp, message}).
 * Sticks to the bottom as lines arrive, unless the reader has scrolled up.
 * Reusable for any log source; knows nothing about managers or polling.
 */
export function LogViewer({ lines, emptyText = 'No log lines yet.', label = 'Log output' }) {
  const ref = useRef(null);
  const following = useRef(true);

  const onScroll = () => {
    const el = ref.current;
    following.current = el.scrollHeight - el.scrollTop - el.clientHeight < FOLLOW_THRESHOLD_PX;
  };

  useEffect(() => {
    const el = ref.current;
    if (el && following.current) el.scrollTop = el.scrollHeight;
  }, [lines]);

  return (
    <div ref={ref} className="log-viewer" onScroll={onScroll} role="log" aria-label={label} tabIndex={0}>
      {lines.length === 0 ? (
        <p className="log-viewer-empty">{emptyText}</p>
      ) : (
        lines.map((line, index) => (
          // Lines are append-only (trimmed from the front), so timestamp + index is stable enough.
          <div key={`${line.timestamp}-${index}`} className="log-line">
            <span className="log-line-time">{formatLogTime(line.timestamp)}</span>
            <span className="log-line-message">{line.message}</span>
          </div>
        ))
      )}
    </div>
  );
}
