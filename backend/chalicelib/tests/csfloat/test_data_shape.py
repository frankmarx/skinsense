"""
Live API shape checks for the CSFloat connector's stored models.

These tests hit the REAL CSFloat API (network + CSFLOAT_API_KEY required,
small quota cost) to catch schema drift: if CSFloat renames or reshapes
fields, these fail while the fully mocked pipeline suites stay green.

They deliberately stay cheap — one request per model, single page, small
limits; they never paginate an item's full listing history. Run them
before deploying or whenever drift is suspected:

    ./venv/bin/python -m pytest chalicelib/tests/csfloat/test_data_shape.py -v
"""
import pytest

from chalicelib.connectors.csfloat.client import fetch_endpoint
from chalicelib.connectors.csfloat.schemas import Listing, ListingDetail

pytestmark = pytest.mark.live

# A liquid item with many active listings.
SHAPE_ITEM = "AK-47 | Redline (Field-Tested)"


def test_listing_shape_price_list(capsys):
    """
    Live GET /listings/price-list: every entry parses as a Listing model
    (the model behind the csfloat_item_listings bronze load).
    """
    data = fetch_endpoint("listings/price-list")
    capsys.readouterr()

    items = data if isinstance(data, list) else data.get("items", [])
    assert items, "price-list returned no entries"

    for item in items:
        Listing(**item)


def test_listing_detail_shape_listings(capsys):
    """
    Live GET /listings (single page): every record parses as a ListingDetail
    model — the same validation silver_transform applies to the bronze
    payload. Also checks the {"data": [...], "cursor": ...} envelope the
    paginating client depends on.
    """
    data = fetch_endpoint(
        "listings", params={"market_hash_name": SHAPE_ITEM, "limit": 10}
    )
    capsys.readouterr()

    assert isinstance(data, dict), "listings envelope should be an object"
    records = data.get("data")
    assert isinstance(records, list) and records, (
        "listings envelope should carry a non-empty 'data' list"
    )

    for record in records:
        ListingDetail(**record)
