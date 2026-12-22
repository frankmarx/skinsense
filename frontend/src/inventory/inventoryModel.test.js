import { describe, expect, it } from 'vitest';
import { joinWithItemMaster } from './inventoryModel';

const itemMaster = [
  { full_name: 'AK-47 | Redline (Field-Tested)', item_type: 'Rifle', base_item: 'AK-47', finish: 'Redline' },
  { full_name: 'Chroma Case', item_type: 'Case', base_item: 'Chroma Case', finish: 'Default' },
  { full_name: '★ Karambit', item_type: 'Knife', base_item: 'Karambit', finish: 'Default' },
  {
    full_name: '★ Karambit | Doppler (Factory New)',
    item_type: 'Knife',
    base_item: 'Karambit',
    finish: 'Doppler',
  },
];

/** The place in the filter tree of one item with this name and phase. */
const pathOf = (name, phase = null) =>
  joinWithItemMaster([{ market_hash_name: name, phase }], itemMaster)[0].path;

describe("an item's place in the filter tree", () => {
  it('comes from the item master', () => {
    expect(pathOf('AK-47 | Redline (Field-Tested)')).toEqual(['Rifle', 'AK-47', 'Redline']);
  });

  it('has no finish level for an item without one', () => {
    expect(pathOf('Chroma Case')).toEqual(['Case', 'Chroma Case']);
  });

  it('calls a knife without a finish Vanilla', () => {
    expect(pathOf('★ Karambit')).toEqual(['Knife', 'Karambit', 'Vanilla']);
  });

  it('includes the phase of a Doppler, known or not', () => {
    const doppler = '★ Karambit | Doppler (Factory New)';
    expect(pathOf(doppler, 'Ruby')).toEqual(['Knife', 'Karambit', 'Doppler', 'Ruby']);
    expect(pathOf(doppler)).toEqual(['Knife', 'Karambit', 'Doppler', 'Unknown phase']);
  });

  it('is under Other when the item master does not have the item', () => {
    expect(pathOf('StatTrak™ AWP | Asiimov (Field-Tested)')).toEqual(['Other', 'AWP', 'Asiimov']);
  });
});
