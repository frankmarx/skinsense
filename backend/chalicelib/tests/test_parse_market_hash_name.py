"""
Tests for parse_market_hash_name: the shared market hash name parser used
by every silver ETL to build item_master rows.

Steam market hash name conventions covered (no database):
- Plain weapons: "AK-47 | Redline (Field-Tested)"
- StatTrak™ weapons: "StatTrak™ AK-47 | Redline (Field-Tested)"
- Knives/gloves (★ marker, with or without StatTrak™)
- Souvenirs: "Souvenir AWP | Asiimov (Field-Tested)"
- No-wear / no-skin items such as cases and stickers
"""
from chalicelib.etl.shared.market_hash_name import parse_market_hash_name


def test_plain_weapon():
    assert parse_market_hash_name("AK-47 | Redline (Field-Tested)") == (
        "AK-47", "Redline", "Field-Tested", False, False
    )


def test_stattrak_weapon():
    assert parse_market_hash_name("StatTrak™ AK-47 | Asiimov (Field-Tested)") == (
        "AK-47", "Asiimov", "Field-Tested", True, False
    )


def test_stattrak_knife():
    assert parse_market_hash_name("★ StatTrak™ Karambit | Fade (Factory New)") == (
        "Karambit", "Fade", "Factory New", True, False
    )


def test_plain_knife():
    assert parse_market_hash_name("★ Karambit | Fade (Factory New)") == (
        "Karambit", "Fade", "Factory New", False, False
    )


def test_glove_star_is_stripped():
    assert parse_market_hash_name("★ Sport Gloves | Vice (Field-Tested)") == (
        "Sport Gloves", "Vice", "Field-Tested", False, False
    )


def test_souvenir_weapon():
    assert parse_market_hash_name("Souvenir AWP | Asiimov (Field-Tested)") == (
        "AWP", "Asiimov", "Field-Tested", False, True
    )


def test_no_wear_case():
    assert parse_market_hash_name("Clutch Case") == (
        "Clutch Case", "Default", "Unknown", False, False
    )


def test_no_wear_sticker():
    assert parse_market_hash_name("Sticker | Crate Smiley") == (
        "Sticker", "Crate Smiley", "Unknown", False, False
    )


def test_stattrak_and_souvenir_are_distinct():
    _, _, _, st_stat, st_souv = parse_market_hash_name("StatTrak™ AWP | Asiimov (Field-Tested)")
    _, _, _, souv_stat, souv_souv = parse_market_hash_name("Souvenir AWP | Asiimov (Field-Tested)")
    assert st_stat is True
    assert st_souv is False
    assert souv_stat is False
    assert souv_souv is True


def test_star_alone_is_not_stattrak():
    # A leading star marks knives/gloves only; it must not imply StatTrak™.
    _, _, _, stat, _ = parse_market_hash_name("★ Karambit | Fade (Factory New)")
    assert stat is False


def test_vanilla_knife_has_default_finish():
    assert parse_market_hash_name("★ Karambit") == (
        "Karambit", "Default", "Unknown", False, False
    )


def test_sticker_variant_and_event_stay_in_finish():
    # "(Holo)" is not a wear, and the tournament after the second "|" is
    # part of the sticker's identity.
    assert parse_market_hash_name("Sticker | Natus Vincere (Holo) | Katowice 2014") == (
        "Sticker", "Natus Vincere (Holo) | Katowice 2014", "Unknown", False, False
    )


def test_distinct_stickers_keep_distinct_finishes():
    holo = parse_market_hash_name("Sticker | Natus Vincere (Holo) | Katowice 2014")
    foil = parse_market_hash_name("Sticker | Natus Vincere (Foil) | Katowice 2014")
    paper = parse_market_hash_name("Sticker | Natus Vincere | Katowice 2014")
    assert len({holo[1], foil[1], paper[1]}) == 3


def test_graffiti_colour_is_not_a_wear():
    assert parse_market_hash_name("Sealed Graffiti | Lambda (Bazooka Pink)") == (
        "Sealed Graffiti", "Lambda (Bazooka Pink)", "Unknown", False, False
    )


def test_souvenir_package_is_not_souvenir_prefix():
    _, _, wear, _, souvenir = parse_market_hash_name("ESL One Cologne 2015 Cobblestone Souvenir Package")
    assert wear == "Unknown"
    assert souvenir is False
