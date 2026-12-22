/**
 * The filter tree: Item Type > Base Item > Finish > Phase. Pure helpers with
 * nothing about inventories in them, so any page that lists items can use them.
 *
 * A path is an item's place in the tree, as labels from the top down:
 * ["Rifle", "AK-47", "Redline"]. A node's ID is its path as one string.
 */

/**
 * An item's path. Levels it doesn't have are left out, and so are levels that
 * only repeat the one above (a sticker's type and base item are both "Sticker").
 */
export function itemPath({ itemType, baseItem, finish, phase }) {
  return [itemType, baseItem, finish, phase].filter(
    (label, level, labels) => label && label !== labels[level - 1],
  );
}

/** ["Rifle", "AK-47"] -> "Rifle/AK-47". Labels are escaped, so one may contain a slash. */
export const pathId = (path) => path.map(encodeURIComponent).join('/');

/** "Rifle/AK-47" -> ["Rifle", "AK-47"], the reverse of pathId. */
export const idPath = (id) => id.split('/').map(decodeURIComponent);

/** How deep a node is: 1 for an item type. */
export const idDepth = (id) => id.split('/').length;

/** The IDs from the top of the tree down to `id`, itself included. */
export function idTrail(id) {
  const parts = id.split('/');
  return parts.map((_, index) => parts.slice(0, index + 1).join('/'));
}

/**
 * Builds the tree from [{ path, count }]. Returns the top nodes, each
 * { id, label, count, children }, with siblings sorted by name. `count` adds
 * up everything under the node.
 */
export function buildFilterTree(items) {
  const root = { children: new Map() };
  items.forEach(({ path, count }) => {
    let parent = root;
    path.forEach((label, index) => {
      if (!parent.children.has(label)) {
        const id = pathId(path.slice(0, index + 1));
        parent.children.set(label, { id, label, count: 0, children: new Map() });
      }
      parent = parent.children.get(label);
      parent.count += count;
    });
  });

  const toSortedList = (children) =>
    [...children.values()]
      .sort((a, b) => a.label.localeCompare(b.label))
      .map((node) => ({ ...node, children: toSortedList(node.children) }));
  return toSortedList(root.children);
}

/** The nodes from the top of the tree down to `id`, or null if it isn't in the tree. */
export function findTrail(tree, id) {
  const trail = [];
  let siblings = tree;
  for (const trailId of idTrail(id)) {
    const node = siblings.find((sibling) => sibling.id === trailId);
    if (!node) return null;
    trail.push(node);
    siblings = node.children;
  }
  return trail;
}
