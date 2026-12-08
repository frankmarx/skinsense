"""
item_master.item_type (item category) normalization.

The category vocabulary is market.csgo.com's full-export ``type`` column,
used as-is: title case words, e.g. "Rifle", "Sniper Rifle", "SMG",
"Shotgun", "Machinegun", "Pistol", "Equipment", "Knife", "Gloves",
"Sticker", "Charm", "Container", "Graffiti", "Music Kit", "Agent",
"Patch", "Collectible", "Pass", "Key", "Tool", "Tag", "Gift".

Skinport has no category field; its category is the first path segment of
each item's ``market_page`` URL (lowercase slugs such as "music-kit",
"heavy"). ``skinport_item_type`` maps those slugs onto the market.csgo.com
vocabulary. Skinport's "rifle" and "heavy" are broader than market.csgo's
types, so they are split by the weapon slug (the next path segment):
AWP/SSG 08/SCAR-20/G3SG1 are "Sniper Rifle", M249/Negev are "Machinegun",
other heavy weapons are "Shotgun". Measured on 2026-12-08 against the
full market.csgo.com export, this matched market.csgo.com's type on every
weapon both sources list.

Override for both sources: Sticker Slabs are "Charm" (market.csgo.com
calls them "Sticker"; Skinport already files them under charm).
"""
from urllib.parse import urlparse

STICKER_SLAB_PREFIX = 'Sticker Slab |'
CHARM = 'Charm'

# Skinport market_page category slug -> item_type. Slugs not listed here
# fall back to title case ("new-thing" -> "New Thing").
SKINPORT_CATEGORY_TYPES = {
    'agent': 'Agent',
    'charm': 'Charm',
    'collectible': 'Collectible',
    'container': 'Container',
    'equipment': 'Equipment',
    'gift': 'Gift',
    'gloves': 'Gloves',
    'graffiti': 'Graffiti',
    'key': 'Key',
    'knife': 'Knife',
    'music-kit': 'Music Kit',
    'pass': 'Pass',
    'patch': 'Patch',
    'pistol': 'Pistol',
    'smg': 'SMG',
    'sticker': 'Sticker',
    'tag': 'Tag',
    'tool': 'Tool',
    # 'rifle' and 'heavy' are split by weapon below.
    'rifle': 'Rifle',
    'heavy': 'Shotgun',
}

# Skinport weapon slugs whose market.csgo.com type differs from the
# category default above.
SKINPORT_WEAPON_TYPES = {
    'awp': 'Sniper Rifle',
    'ssg-08': 'Sniper Rifle',
    'scar-20': 'Sniper Rifle',
    'g3sg1': 'Sniper Rifle',
    'm249': 'Machinegun',
    'negev': 'Machinegun',
}


def apply_item_type_overrides(market_hash_name: str, item_type: str | None) -> str | None:
    """
    Applies the cross-source category rules to a source's item_type:
    Sticker Slabs are always "Charm".
    """
    if market_hash_name.startswith(STICKER_SLAB_PREFIX):
        return CHARM
    return item_type


def market_csgo_item_type(market_hash_name: str, raw_type: str | None) -> str | None:
    """
    item_type for a market.csgo.com full-export row: the export's ``type``
    as-is (None when the export has none), plus the overrides.
    """
    item_type = raw_type.strip() if isinstance(raw_type, str) and raw_type.strip() else None
    return apply_item_type_overrides(market_hash_name, item_type)


def skinport_category_path(market_page: str | None) -> list[str]:
    """
    The path segments after ``/market/`` in a Skinport market_page URL,
    e.g. "https://skinport.com/market/rifle/m4a1-s?item=Nightmare" ->
    ["rifle", "m4a1-s"]. Empty when the URL is missing or has no
    /market/ path.
    """
    if not market_page:
        return []
    parts = [p for p in urlparse(market_page).path.split('/') if p]
    if not parts or parts[0] != 'market':
        return []
    return parts[1:]


def skinport_item_type(market_hash_name: str, market_page: str | None) -> str | None:
    """
    item_type for a Skinport /v1/items record, derived from its
    market_page URL and mapped to market.csgo.com's vocabulary (see the
    module docstring), plus the overrides. None when the URL carries no
    category.
    """
    path = skinport_category_path(market_page)
    if not path:
        return apply_item_type_overrides(market_hash_name, None)
    category = path[0].lower()
    weapon = path[1].lower() if len(path) > 1 else None
    if category in ('rifle', 'heavy') and weapon in SKINPORT_WEAPON_TYPES:
        item_type = SKINPORT_WEAPON_TYPES[weapon]
    else:
        item_type = SKINPORT_CATEGORY_TYPES.get(category) or category.replace('-', ' ').title()
    return apply_item_type_overrides(market_hash_name, item_type)
