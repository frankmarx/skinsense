"""
Tests for item_master.item_type (category) normalization. Pure functions:
no database, no network.

Run just this suite:
    ./venv/bin/python -m pytest chalicelib/tests/test_item_type.py -v
"""
import pytest

from chalicelib.etl.shared.item_type import (
    market_csgo_item_type,
    skinport_category_path,
    skinport_item_type,
)


@pytest.mark.parametrize('name, market_page, expected', [
    ('M4A1-S | Nightmare (Field-Tested)', 'https://skinport.com/market/rifle/m4a1-s?item=Nightmare', 'Rifle'),
    ('AWP | Asiimov (Field-Tested)', 'https://skinport.com/market/rifle/awp?item=Asiimov', 'Sniper Rifle'),
    ('SSG 08 | Blood in the Water (Factory New)', 'https://skinport.com/market/rifle/ssg-08?item=X', 'Sniper Rifle'),
    ('Nova | Hyper Beast (Field-Tested)', 'https://skinport.com/market/heavy/nova?item=X', 'Shotgun'),
    ('Negev | Power Loader (Field-Tested)', 'https://skinport.com/market/heavy/negev?item=X', 'Machinegun'),
    ('MP9 | Storm (Factory New)', 'https://skinport.com/market/smg/mp9?item=Storm', 'SMG'),
    ('★ Skeleton Knife | Fade (Minimal Wear)', 'https://skinport.com/market/knife/skeleton-knife?item=Fade', 'Knife'),
    ('★ Sport Gloves | Nocts (Field-Tested)', 'https://skinport.com/market/gloves/sport-gloves?item=Nocts', 'Gloves'),
    ('StatTrak™ Music Kit | Noisestorm, Crab Rave', 'https://skinport.com/market/music-kit?item=X', 'Music Kit'),
    ('Clutch Case', 'https://skinport.com/market/container?item=Clutch%20Case', 'Container'),
    ('Sticker | Crown (Foil)', 'https://skinport.com/market/sticker?item=Crown', 'Sticker'),
    # Unknown slugs fall back to title case.
    ('Some New Thing', 'https://skinport.com/market/new-thing?item=X', 'New Thing'),
    # No category in the URL.
    ('Mystery', None, None),
    ('Mystery', 'https://skinport.com/item/mystery', None),
])
def test_skinport_item_type(name, market_page, expected):
    assert skinport_item_type(name, market_page) == expected


@pytest.mark.parametrize('name, market_page', [
    ('Sticker Slab | NiKo | Paris 2023', 'https://skinport.com/market/charm?item=X'),
    ('Sticker Slab | NiKo | Paris 2023', 'https://skinport.com/market/sticker?item=X'),
    ('Sticker Slab | NiKo | Paris 2023', None),
])
def test_skinport_sticker_slabs_are_charms(name, market_page):
    assert skinport_item_type(name, market_page) == 'Charm'


@pytest.mark.parametrize('name, raw_type, expected', [
    ('AWP | Asiimov (Field-Tested)', 'Sniper Rifle', 'Sniper Rifle'),
    ('Clutch Case', 'Container', 'Container'),
    ('Music Kit | Noisestorm, Crab Rave', None, None),
    ('Music Kit | Noisestorm, Crab Rave', '  ', None),
    # Sticker Slabs are "Charm" whatever market.csgo.com says.
    ('Sticker Slab | NiKo | Paris 2023', 'Sticker', 'Charm'),
    ('Sticker Slab | NiKo | Paris 2023', None, 'Charm'),
])
def test_market_csgo_item_type(name, raw_type, expected):
    assert market_csgo_item_type(name, raw_type) == expected


def test_skinport_category_path():
    assert skinport_category_path('https://skinport.com/market/rifle/m4a1-s?item=Nightmare') == ['rifle', 'm4a1-s']
    assert skinport_category_path('https://skinport.com/market/sticker?item=X') == ['sticker']
    assert skinport_category_path('') == []
