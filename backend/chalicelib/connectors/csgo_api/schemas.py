from typing import Optional

from pydantic import BaseModel


class SkinWeapon(BaseModel):
    """The base item of a skin."""
    weapon_id: int                 # The game's def_index (AK-47 is 7, Karambit 507)
    name: str


class Skin(BaseModel):
    """One skin and paint from CSGO-API skins.json. Fields we don't load are ignored."""
    name: str                      # Market name without wear or prefixes, e.g. "★ Karambit | Doppler"
    weapon: SkinWeapon
    paint_index: Optional[int] = None  # Sent as a string; None for vanilla knives
    phase: Optional[str] = None    # Doppler-style phase ("Phase 2", "Ruby"), else None
