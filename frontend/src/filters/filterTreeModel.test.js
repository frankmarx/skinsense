import { describe, expect, it } from 'vitest';
import { buildFilterTree, findTrail, idPath, idTrail, itemPath, pathId } from './filterTreeModel';

describe('itemPath', () => {
  it('goes item type, base item, finish, phase', () => {
    const item = { itemType: 'Knife', baseItem: 'Karambit', finish: 'Doppler', phase: 'Ruby' };
    expect(itemPath(item)).toEqual(['Knife', 'Karambit', 'Doppler', 'Ruby']);
  });

  it('leaves out levels the item does not have', () => {
    const item = { itemType: 'Case', baseItem: 'Chroma Case', finish: null, phase: null };
    expect(itemPath(item)).toEqual(['Case', 'Chroma Case']);
  });

  it('leaves out a level that repeats the one above', () => {
    const item = { itemType: 'Sticker', baseItem: 'Sticker', finish: 'Crown (Foil)', phase: null };
    expect(itemPath(item)).toEqual(['Sticker', 'Crown (Foil)']);
  });
});

describe('node IDs', () => {
  it('survive a label with a slash in it', () => {
    const path = ['Sticker', 'Win/Loss'];
    expect(idPath(pathId(path))).toEqual(path);
    expect(idTrail(pathId(path))).toHaveLength(2);
  });

  it('list the nodes from the top down', () => {
    expect(idTrail('Rifle/AK-47/Redline')).toEqual(['Rifle', 'Rifle/AK-47', 'Rifle/AK-47/Redline']);
  });
});

describe('buildFilterTree', () => {
  const tree = buildFilterTree([
    { path: ['Rifle', 'AWP', 'Asiimov'], count: 1 },
    { path: ['Rifle', 'AK-47', 'Redline'], count: 2 },
    { path: ['Rifle', 'AK-47', 'Asiimov'], count: 1 },
    { path: ['Case', 'Chroma Case'], count: 10 },
  ]);

  it('sorts siblings by name', () => {
    expect(tree.map((node) => node.label)).toEqual(['Case', 'Rifle']);
    expect(tree[1].children.map((node) => node.label)).toEqual(['AK-47', 'AWP']);
  });

  it('counts everything under a node', () => {
    const [rifle, ak] = findTrail(tree, 'Rifle/AK-47');
    expect(rifle.count).toBe(4);
    expect(ak.count).toBe(3);
  });

  it('keeps finishes with the same name apart', () => {
    expect(findTrail(tree, 'Rifle/AK-47/Asiimov')).not.toBeNull();
    expect(findTrail(tree, 'Rifle/AWP/Asiimov')).not.toBeNull();
  });

  it('finds no trail for a node that is not in the tree', () => {
    expect(findTrail(tree, 'Rifle/M4A4')).toBeNull();
  });
});
