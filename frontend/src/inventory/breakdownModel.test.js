import { describe, expect, it } from 'vitest';
import { pathId } from '../filters/filterTreeModel';
import { breakdownTiles, breakdownTitle, drawnTiles, sumTiles, valueItems } from './breakdownModel';

/** Worth 100 in all, so a tile's value is also its percentage. */
const items = [
  { path: ['Pistol', 'Desert Eagle', 'Blaze'], value: 30 },
  { path: ['Pistol', 'Desert Eagle', 'Printstream'], value: 10 },
  { path: ['Pistol', 'Glock-18', 'Fade'], value: 15 },
  { path: ['Rifle', 'AK-47', 'Redline'], value: 5 },
  { path: ['Rifle', 'AWP', 'Asiimov'], value: 20 },
  { path: ['Case', 'Chroma Case'], value: 20 },
];

/** Node IDs from readable paths: real IDs escape spaces ("Pistol/Desert%20Eagle"). */
const toIds = (paths) => paths.map((path) => pathId(path.split('/')));

/** The breakdown for the checked paths, as its title and { tile path: lit }. */
function breakdown(checkedPaths) {
  const selection = toIds(checkedPaths);
  const tiles = breakdownTiles(items, selection);
  return {
    title: breakdownTitle(tiles, selection),
    tiles: Object.fromEntries(tiles.map((tile) => [tile.path.join('/'), tile.checked])),
  };
}

// The same rows as the table in docs/reference/inventory.md.
describe('which level the breakdown shows', () => {
  it('shows every item type when nothing is checked', () => {
    expect(breakdown([])).toEqual({
      title: 'All Items',
      tiles: { Pistol: false, Rifle: false, Case: false },
    });
  });

  it('shows every item type, with the checked one lit', () => {
    expect(breakdown(['Pistol'])).toEqual({
      title: 'All Items',
      tiles: { Pistol: true, Rifle: false, Case: false },
    });
  });

  it('shows a checked base item among its siblings', () => {
    expect(breakdown(['Rifle/AK-47'])).toEqual({
      title: 'Rifles',
      tiles: { 'Rifle/AK-47': true, 'Rifle/AWP': false },
    });
  });

  it('shows a checked item type in full next to a checked base item', () => {
    expect(breakdown(['Pistol', 'Rifle/AK-47'])).toEqual({
      title: 'Pistols and Rifles',
      tiles: {
        'Pistol/Desert Eagle': true,
        'Pistol/Glock-18': true,
        'Rifle/AK-47': true,
        'Rifle/AWP': false,
      },
    });
  });

  it('shows a checked finish among its siblings', () => {
    expect(breakdown(['Pistol/Desert Eagle/Blaze'])).toEqual({
      title: 'Desert Eagles',
      tiles: { 'Pistol/Desert Eagle/Blaze': true, 'Pistol/Desert Eagle/Printstream': false },
    });
  });

  it('shows a checked base item in full next to a checked finish', () => {
    expect(breakdown(['Pistol/Desert Eagle/Blaze', 'Pistol/Glock-18'])).toEqual({
      title: 'Desert Eagles and Glock-18s',
      tiles: {
        'Pistol/Desert Eagle/Blaze': true,
        'Pistol/Desert Eagle/Printstream': false,
        'Pistol/Glock-18/Fade': true,
      },
    });
  });

  it('keeps an item that has no deeper level as its own tile', () => {
    expect(breakdown(['Pistol/Desert Eagle/Blaze', 'Case/Chroma Case'])).toEqual({
      title: 'Chroma Case and Desert Eagles',
      tiles: {
        'Pistol/Desert Eagle/Blaze': true,
        'Pistol/Desert Eagle/Printstream': false,
        'Case/Chroma Case': true,
      },
    });
  });
});

describe('breakdownTitle', () => {
  const title = (...checkedPaths) => breakdownTitle([], toIds(checkedPaths));

  it('uses plurals that are not just an added s', () => {
    expect(title('Knife/Karambit')).toBe('Knives');
    expect(title('Knife/Bowie Knife/Fade')).toBe('Bowie Knives');
    expect(title('Pistol/USP-S/Orion')).toBe('USP-S');
  });

  it('names the finish when the tiles are phases', () => {
    expect(title('Knife/Karambit/Doppler/Ruby')).toBe('Karambit Doppler');
  });

  it('falls back to the item types past two names', () => {
    expect(title('Pistol/Desert Eagle/Blaze', 'Pistol/Glock-18/Fade', 'Rifle/AWP/Asiimov')).toBe(
      'Pistols and Rifles',
    );
  });
});

describe('tile values', () => {
  it('puts the most valuable first', () => {
    expect(breakdownTiles(items, []).map((tile) => tile.value)).toEqual([55, 25, 20]);
  });

  it('keeps shares out of the whole inventory when narrowed', () => {
    const [awp, ak] = breakdownTiles(items, ['Rifle/AK-47']);
    expect(awp.share).toBeCloseTo(0.2);
    expect(ak.share).toBeCloseTo(0.05);
  });

  it('gives shares of 0 when nothing has a price', () => {
    const [tile] = breakdownTiles([{ path: ['Rifle', 'AK-47'], value: 0 }], []);
    expect(tile.share).toBe(0);
  });
});

describe('valueItems', () => {
  const path = ['Knife', 'Karambit', 'Doppler'];
  const row = { market_hash_name: 'Karambit', phase: 'Ruby', amount: 1, path };
  const prices = [
    { market_hash_name: 'Karambit', phase: 'Ruby', price: 9000 },
    { market_hash_name: 'Karambit', phase: 'Phase 2', price: 1500 },
    { market_hash_name: 'Chroma Case', price: 4 },
  ];

  it('prices each phase separately', () => {
    const values = valueItems([row, { ...row, phase: 'Phase 2' }], prices).map((item) => item.value);
    expect(values).toEqual([9000, 1500]);
  });

  it('multiplies by the amount', () => {
    const cases = { market_hash_name: 'Chroma Case', phase: null, amount: 10, path: ['Case', 'Chroma Case'] };
    expect(valueItems([cases], prices)[0].value).toBe(40);
  });

  it('counts an item without a price as 0', () => {
    expect(valueItems([{ ...row, phase: 'Sapphire' }], prices)[0].value).toBe(0);
  });
});

describe('drawnTiles', () => {
  /** `count` AK-47 finishes, most valuable first. Only the cheapest is checked. */
  const finishTiles = (count) =>
    breakdownTiles(
      Array.from({ length: count }, (_, index) => ({
        path: ['Rifle', 'AK-47', `Finish ${index}`],
        value: count - index,
      })),
      toIds([`Rifle/AK-47/Finish ${count - 1}`]),
    );

  it('draws up to 16 tiles as they are', () => {
    const drawn = drawnTiles(finishTiles(16));
    expect(drawn).toHaveLength(16);
    expect(drawn[0]).toMatchObject({ name: 'Finish 0', context: 'AK-47' });
    expect(drawn.every((tile) => tile.id)).toBe(true);
  });

  it('puts the cheapest together past 16, in a tile that cannot be clicked', () => {
    const tiles = finishTiles(20);
    const drawn = drawnTiles(tiles);
    expect(drawn).toHaveLength(16);
    expect(drawn[15]).toMatchObject({ id: null, name: '5 more', checked: true });
    expect(sumTiles(drawn).value).toBe(sumTiles(tiles).value);
  });
});
