import { useEffect, useState } from 'react';
import { useMediaQuery } from '../hooks/useMediaQuery';

/** When SidebarLayout has room for the sidebar beside the content. Matches the breakpoint in index.css. */
const BESIDE_CONTENT = '(min-width: 900px)';

/**
 * Whether a page's sidebar is shown: [shown, setShown]. It starts shown when
 * it fits beside the content and hidden when it would sit above it, and goes
 * back to that when the window crosses between the two.
 */
export function useSidebarShown() {
  const fitsBeside = useMediaQuery(BESIDE_CONTENT);
  const [shown, setShown] = useState(fitsBeside);
  useEffect(() => setShown(fitsBeside), [fitsBeside]);
  return [shown, setShown];
}
