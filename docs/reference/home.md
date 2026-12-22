# Home page data

`/home` shows three cards about the signed-in user's inventory. Each reads a spoofed JSON file in `frontend/src/home/` for now. The files are the guide for the queries that will replace them: keep the shapes, and only the functions in `homeSource.js` change.

An item is its `market_hash_name` plus `phase` (null unless it's a Doppler), because phases of one name sell for very different prices. Prices are USD dollars and days are UTC dates (`YYYY-MM-DD`). `as_of` is the latest day with prices, which is not always today: prices load once a day ([jobs.md](jobs.md)).

## Ranges

Overview and Big Movers hold one block per range, under `ranges`:

| Key | Compares the latest day with | Points in the Overview graph |
|---|---|---|
| `D` | the day before | 2 |
| `W` | 7 days before | 8, daily |
| `M` | 30 days before | 31, daily |
| `Y` | 364 days before | 53, weekly |

## Overview: `mockOverview.json`

```json
{
  "as_of": "2026-12-21",
  "ranges": {
    "D": {
      "start_value": 6273.21,
      "end_value": 6296.41,
      "change": 23.2,
      "change_pct": 0.37,
      "points": [
        { "day": "2026-12-20", "value": 6273.21 },
        { "day": "2026-12-21", "value": 6296.41 }
      ]
    }
  }
}
```

`value` is the whole inventory on that day: each item's price x its `amount`, added up. `start_value` and `end_value` are the first and last points. `change_pct` is a percent (0.37 means 0.37%).

## Big Movers: `mockBigMovers.json`

```json
"D": {
  "start_day": "2026-12-20",
  "end_day": "2026-12-21",
  "up": [
    {
      "market_hash_name": "★ Sport Gloves | Vice (Field-Tested)",
      "phase": null,
      "start_price": 891.61,
      "end_price": 912.4,
      "change": 20.79,
      "change_pct": 2.33
    }
  ],
  "down": []
}
```

`up` and `down` hold at most two items each, biggest change in dollars first. Prices are for one copy. A list is shorter, or empty, when fewer items moved that way.

## Best place to sell: `mockBestMarkets.json`

```json
{
  "as_of": "2026-12-21",
  "items": [
    {
      "market_hash_name": "★ Karambit | Fade (Factory New)",
      "phase": null,
      "offers": [
        { "marketplace": "Skinport", "lowest_price": 1978.5 },
        { "marketplace": "CSFloat", "lowest_price": 1889.0 }
      ]
    }
  ]
}
```

The user's three most valuable items. Each has one offer per marketplace that lists it, where `lowest_price` is the cheapest listing there (`item_day_listing.min_price`). The card picks the highest one and works out the gaps. These are asking prices before fees, not sale prices.

## Not decided yet

The spoofed numbers assume the first answer to each:

- **An item's price:** the lowest `min_price` across marketplaces, since all three provide it, or something else.
- **Items bought or sold during a range:** price the items owned today across the whole range, so the line shows only market movement, or use what was owned on each day, which needs inventory history.
