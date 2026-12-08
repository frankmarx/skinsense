"""
Pydantic models for market.csgo.com API responses.

Endpoint behavior was verified by probing; docs are a JS app. Money is integer USD mills (26935 = $26.935);
the full-export chunk rows are positional arrays, so the loader zips them
with the index ``format`` before validating against these models.
"""
from pydantic import BaseModel, Field
from typing import List, Optional


# ===========================================================================
# GET /api/full-export/USD.json (index)
# Current chunk list plus the column order. Public (keyless).
# ===========================================================================
class FullExportIndex(BaseModel):
    """The full-export index: chunk filenames and row column order."""
    success: bool
    time: int
    currency: str
    format: List[str]
    items: List[str]


# ===========================================================================
# GET /api/full-export/{chunk}.json
# One chunk of up to 10,000 listings, covering every item. Public (keyless).
# Rows are positional arrays in the index ``format`` order; the model below
# describes a row after zipping with ``format``. Fields beyond the listing
# identity/name/price are optional because the provider regenerates the
# format list and not every item type carries float/pattern attributes.
# ===========================================================================
class FullExportListing(BaseModel):
    """A single market.csgo.com listing row from a full-export chunk."""
    price: int                     # USD mills (26935 = $26.935)
    id: int                        # market.csgo.com offer id - silver listing key
    market_hash_name: str
    classid: int                   # Steam classid (item appearance; shared by many listings)
    instanceid: int                # Steam instanceid (item appearance; shared by many listings)
    real_instance: Optional[float] = None
    asset: Optional[float] = None
    old_price: Optional[float] = None
    stamp: Optional[str] = None    # when this offer was listed (UTC)
    base_id: Optional[float] = None
    # Named 'float' in the API; renamed here because a field named 'float'
    # shadows the builtin inside the class body and corrupts later
    # annotations. Validated by alias.
    float_value: Optional[str] = Field(None, alias="float")
    phase: Optional[str] = None    # Doppler/finish phase where applicable
    paintseed: Optional[int] = None
    paintindex: Optional[int] = None
    stickers: Optional[str] = None  # sticker ids by slot, '|'-separated
    type: Optional[str] = None      # item category (e.g. "Sniper Rifle")
    chance_to_transfer: Optional[float] = None  # observed as int or decimal
    source: Optional[str] = None
    inspect_certificate: Optional[str] = None


# ===========================================================================
# GET /api/v2/prices/USD.json
# Per-item price summary for every item with an offer. Public (keyless).
# Envelope: {"success", "time", "currency", "items": [PriceSummary, ...]}.
# ===========================================================================
class PriceSummary(BaseModel):
    """One item's offer summary from /v2/prices/USD.json."""
    market_hash_name: str
    volume: int                    # number of offers
    price: float                   # lowest offer, USD dollars (API sends "69.014")
