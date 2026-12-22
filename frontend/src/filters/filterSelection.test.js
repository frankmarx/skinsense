import { describe, expect, it } from 'vitest';
import { checkState, matchesSelection, toggleNode, topmostOnly } from './filterSelection';
import { buildFilterTree } from './filterTreeModel';

const tree = buildFilterTree(
  [
    ['Pistol', 'Tec-9', 'Avalanche'],
    ['Pistol', 'Tec-9', 'Isaac'],
    ['Pistol', 'Glock-18', 'Fade'],
    ['Pistol', 'Glock-18', 'Vogue'],
    ['Rifle', 'AK-47', 'Redline'],
    ['Rifle', 'AWP', 'Asiimov'],
  ].map((path) => ({ path, count: 1 })),
);

/** The selection after clicking each checkbox in turn, sorted because its order means nothing. */
const click = (selection, ...ids) =>
  ids.reduce((current, id) => toggleNode(tree, current, id), selection).sort();

describe('checking a node', () => {
  it('adds it to the selection', () => {
    expect(click([], 'Pistol/Tec-9/Avalanche')).toEqual(['Pistol/Tec-9/Avalanche']);
  });

  it('replaces the nodes checked under it', () => {
    expect(click(['Pistol/Tec-9/Avalanche', 'Rifle'], 'Pistol')).toEqual(['Pistol', 'Rifle']);
  });

  it('becomes checking the parent once all its children are checked', () => {
    expect(click(['Pistol/Tec-9/Avalanche'], 'Pistol/Tec-9/Isaac')).toEqual([
      'Pistol/Tec-9',
    ]);
  });

  it('carries on up when that completes the level above too', () => {
    const selection = ['Pistol/Glock-18', 'Pistol/Tec-9/Avalanche'];
    expect(click(selection, 'Pistol/Tec-9/Isaac')).toEqual(['Pistol']);
  });

  it('becomes checking the parent when it is the only child', () => {
    expect(click([], 'Rifle/AK-47/Redline')).toEqual(['Rifle/AK-47']);
  });

  it('keeps the item types separate when all of them are checked', () => {
    expect(click([], 'Pistol', 'Rifle')).toEqual(['Pistol', 'Rifle']);
  });

  it('ignores a node that is not in the tree', () => {
    expect(click(['Rifle'], 'Knife')).toEqual(['Rifle']);
  });
});

describe('unchecking a node', () => {
  it('removes it from the selection', () => {
    expect(click(['Pistol', 'Rifle'], 'Pistol')).toEqual(['Rifle']);
  });

  it('keeps its siblings checked when the parent was checked', () => {
    expect(click(['Pistol/Tec-9'], 'Pistol/Tec-9/Avalanche')).toEqual([
      'Pistol/Tec-9/Isaac',
    ]);
  });

  it('keeps everything else checked when a node two levels up was checked', () => {
    expect(click(['Pistol', 'Rifle'], 'Pistol/Tec-9/Avalanche')).toEqual([
      'Pistol/Glock-18',
      'Pistol/Tec-9/Isaac',
      'Rifle',
    ]);
  });

  it('is undone by checking it again', () => {
    expect(click(['Pistol'], 'Pistol/Glock-18/Fade', 'Pistol/Glock-18/Fade')).toEqual(['Pistol']);
  });
});

describe('topmostOnly', () => {
  it('drops a node when one above it is in the list too', () => {
    expect(topmostOnly(['Rifle/AK-47', 'Rifle', 'Pistol/Tec-9', 'Rifle/AK-47/Redline'])).toEqual([
      'Rifle',
      'Pistol/Tec-9',
    ]);
  });

  it('keeps nodes that only share a parent', () => {
    const ids = ['Rifle/AK-47', 'Rifle/AWP'];
    expect(topmostOnly(ids)).toEqual(ids);
  });
});

describe('checkState', () => {
  const selection = ['Pistol/Tec-9'];

  it.each([
    ['Pistol/Tec-9', 'checked'],
    ['Pistol/Tec-9/Avalanche', 'checked'],
    ['Pistol', 'partial'],
    ['Pistol/Glock-18', 'unchecked'],
    ['Rifle', 'unchecked'],
  ])('%s is %s', (id, state) => {
    expect(checkState(selection, id)).toBe(state);
  });

  it('does not mix up names that start the same', () => {
    expect(checkState(['Rifle/M4A1-S'], 'Rifle/M4A1')).toBe('unchecked');
  });
});

describe('matchesSelection', () => {
  it('shows every item when nothing is checked', () => {
    expect(matchesSelection([], 'Rifle/AK-47/Redline')).toBe(true);
  });

  it('shows an item when any checked node contains it', () => {
    const selection = ['Pistol', 'Rifle/AK-47'];
    expect(matchesSelection(selection, 'Pistol/Glock-18/Fade')).toBe(true);
    expect(matchesSelection(selection, 'Rifle/AK-47/Redline')).toBe(true);
    expect(matchesSelection(selection, 'Rifle/AWP/Asiimov')).toBe(false);
  });
});
