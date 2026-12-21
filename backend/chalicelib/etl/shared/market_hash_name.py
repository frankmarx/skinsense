# The five exterior wears. A name only has a wear when it ends in one of
# these in parentheses; any other parenthesized text (a sticker's "(Holo)",
# a graffiti colour) is part of the finish.
WEARS = ('Factory New', 'Minimal Wear', 'Field-Tested', 'Well-Worn', 'Battle-Scarred')

NO_WEAR = 'Unknown'
NO_FINISH = 'Default'


def parse_market_hash_name(hash_name: str):
    """
    Parses a CS2 market hash name into components.

    A leading "★" marks knives/gloves only; StatTrak™ is a "StatTrak™"
    prefix (also after the star, e.g. "★ StatTrak™ Karambit | Fade");
    "Souvenir" is a prefix on souvenir variants. All of these prefixes are
    removed from the returned item_type and surfaced as flags.

    The wear is read only from a trailing "(<wear>)" naming one of
    ``WEARS``. Stickers, patches, graffiti and charms have no wear: their
    parenthesized variant and tournament stay in the finish, so distinct
    stickers keep distinct finishes. The finish is everything after the
    first "|".

    Examples:
        "AK-47 | Redline (Field-Tested)"                 -> ("AK-47", "Redline", "Field-Tested", False, False)
        "StatTrak™ AK-47 | Redline (Field-Tested)"       -> ("AK-47", "Redline", "Field-Tested", True, False)
        "★ StatTrak™ Karambit | Fade (Factory New)"      -> ("Karambit", "Fade", "Factory New", True, False)
        "★ Karambit | Fade (Factory New)"                -> ("Karambit", "Fade", "Factory New", False, False)
        "★ Karambit"                                     -> ("Karambit", "Default", "Unknown", False, False)
        "Souvenir AWP | Asiimov (Field-Tested)"          -> ("AWP", "Asiimov", "Field-Tested", False, True)
        "Clutch Case"                                    -> ("Clutch Case", "Default", "Unknown", False, False)
        "Sticker | Crate Smiley"                         -> ("Sticker", "Crate Smiley", "Unknown", False, False)
        "Sticker | Natus Vincere (Holo) | Katowice 2014" -> ("Sticker", "Natus Vincere (Holo) | Katowice 2014", "Unknown", False, False)
    Returns: (item_type, skin, wear, stat_track, souvenir)
    """
    clean_name = hash_name.strip()
    stat_track = False
    souvenir = False

    # Strip modifier prefixes ("★", "StatTrak™", "Souvenir") from the front
    # of the name; they may combine (e.g. "★ StatTrak™ Karambit"). The star
    # only ever marks knives/gloves, so removing it never changes the gun
    # name; StatTrak™ and Souvenir are surfaced as flags instead.
    changed = True
    while changed:
        changed = False
        for prefix in ("★ StatTrak™", "StatTrak™", "★", "Souvenir"):
            if clean_name.startswith(prefix):
                if "StatTrak" in prefix:
                    stat_track = True
                if prefix == "Souvenir":
                    souvenir = True
                clean_name = clean_name[len(prefix):].strip()
                changed = True
                break

    wear = NO_WEAR
    for candidate in WEARS:
        suffix = f"({candidate})"
        if clean_name.endswith(suffix):
            wear = candidate
            clean_name = clean_name[:-len(suffix)].strip()
            break

    # Split gun and skin at the first "|"; the skin keeps any later ones.
    if "|" in clean_name:
        gun_name, skin = clean_name.split("|", 1)
        gun_name, skin = gun_name.strip(), skin.strip()
    else:
        gun_name = clean_name
        skin = NO_FINISH

    return gun_name, skin, wear, stat_track, souvenir
