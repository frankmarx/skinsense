import { useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { toggleNode } from './filterSelection';
import { findTrail } from './filterTreeModel';

const PARAM = 'filter';

/**
 * The checked filters for `tree`, kept in the URL (?filter=Rifle/AK-47, once
 * per checked node) so they survive a refresh and can be shared. IDs that
 * aren't in the tree are ignored.
 *
 * Returns { selection, toggle, clear }; see filterSelection.js.
 */
export function useFilterSelection(tree) {
  const [searchParams, setSearchParams] = useSearchParams();
  const selection = useMemo(
    () => searchParams.getAll(PARAM).filter((id) => findTrail(tree, id)),
    [searchParams, tree],
  );

  // Replaces the history entry, so Back leaves the page instead of undoing one checkbox at a time.
  const save = (ids) =>
    setSearchParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete(PARAM);
        ids.forEach((id) => next.append(PARAM, id));
        return next;
      },
      { replace: true },
    );

  return {
    selection,
    toggle: (id) => save(toggleNode(tree, selection, id)),
    clear: () => save([]),
  };
}
