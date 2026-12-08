def parse_market_hash_name(hash_name: str):
    """
    Parses a CS2 market hash name into components.

    A leading "★" marks knives/gloves only; StatTrak™ is a "StatTrak™"
    prefix (also after the star, e.g. "★ StatTrak™ Karambit | Fade");
    "Souvenir" is a prefix on souvenir variants. All of these prefixes are
    removed from the returned item_type and surfaced as flags.

    Examples:
        "AK-47 | Redline (Field-Tested)"                 -> ("AK-47", "Redline", "Field-Tested", False, False)
        "StatTrak™ AK-47 | Redline (Field-Tested)"       -> ("AK-47", "Redline", "Field-Tested", True, False)
        "★ StatTrak™ Karambit | Fade (Factory New)"      -> ("Karambit", "Fade", "Factory New", True, False)
        "★ Karambit | Fade (Factory New)"                -> ("Karambit", "Fade", "Factory New", False, False)
        "Souvenir AWP | Asiimov (Field-Tested)"          -> ("AWP", "Asiimov", "Field-Tested", False, True)
        "Clutch Case"                                    -> ("Clutch Case", "Default", "Unknown", False, False)
        "Sticker | Crate Smiley"                         -> ("Sticker", "Crate Smiley", "Unknown", False, False)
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

    # Extract wear: everything inside the last set of parentheses
    wear = "Unknown"
    if "(" in clean_name and ")" in clean_name:
        wear = clean_name[clean_name.find("(")+1:clean_name.find(")")]
        # Remove the wear part from the name for gun/skin splitting
        clean_name = clean_name[:clean_name.find("(")].strip()

    # Split gun and skin
    if "|" in clean_name:
        parts = clean_name.split("|")
        gun_name = parts[0].strip()
        skin = parts[1].strip()
    else:
        gun_name = clean_name
        skin = "Default"

    return gun_name, skin, wear, stat_track, souvenir
