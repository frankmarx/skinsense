/**
 * Which nodes of a filter tree are checked. A selection is a list of node IDs
 * holding only the topmost ones: checking Rifle is just ["Rifle"], and
 * everything under it counts as checked too.
 */
import { findTrail, idTrail } from './filterTreeModel';

/** Whether `id` is checked, itself or through a node above it. */
export const isChecked = (selection, id) => idTrail(id).some((trailId) => selection.includes(trailId));

/** Only the topmost of `ids`: Rifle/AK-47 is dropped when Rifle is there too, since Rifle covers it. */
export const topmostOnly = (ids) =>
  ids.filter((id) => !idTrail(id).slice(0, -1).some((parentId) => ids.includes(parentId)));

/** 'checked', 'partial' (only some of what's under it is checked) or 'unchecked'. */
export function checkState(selection, id) {
  if (isChecked(selection, id)) return 'checked';
  return selection.some((selected) => selected.startsWith(`${id}/`)) ? 'partial' : 'unchecked';
}

/** Checks a node. When that completes a parent's children, the parent is checked instead. */
function check(selection, trail) {
  const node = trail[trail.length - 1];
  const next = [...selection.filter((id) => !id.startsWith(`${node.id}/`)), node.id];
  const parent = trail[trail.length - 2];
  const completesParent = parent?.children.every((child) => next.includes(child.id));
  return completesParent ? check(next, trail.slice(0, -1)) : next;
}

/** Unchecks a node. When it was checked through a node above, everything else under that one stays checked. */
function uncheck(selection, trail) {
  const checkedAt = trail.findIndex((node) => selection.includes(node.id));
  const others = trail
    .slice(checkedAt, -1)
    .flatMap((node, index) => {
      const nextInTrail = trail[checkedAt + index + 1];
      return node.children.filter((child) => child.id !== nextInTrail.id);
    })
    .map((node) => node.id);
  return [...selection.filter((id) => id !== trail[checkedAt].id), ...others];
}

/** The selection after clicking a node's checkbox. A partly checked node becomes checked. */
export function toggleNode(tree, selection, id) {
  const trail = findTrail(tree, id);
  if (!trail) return selection;
  return isChecked(selection, id) ? uncheck(selection, trail) : check(selection, trail);
}

/** Whether the item with this path ID passes the filters. Everything does when nothing is checked. */
export const matchesSelection = (selection, itemId) =>
  selection.length === 0 || isChecked(selection, itemId);
