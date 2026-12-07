"""
Tests for parse_market_hash_name: the shared market hash name parser used
by every silver loader to build item_master rows.

Steam market hash name conventions covered (no database):
- Plain weapons: "AK-47 | Redline (Field-Tested)"
- StatTrak™ weapons: "StatTrak™ AK-47 | Redline (Field-Tested)"
- Knives/gloves (★ marker, with or without StatTrak™)
- Souvenirs: "Souvenir AWP | Asiimov (Field-Tested)"
- No-wear / no-skin items such as cases and stickers
"""
from chalicelib.event_definition.helpers.csfloat_helpers import parse_market_hash_name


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
