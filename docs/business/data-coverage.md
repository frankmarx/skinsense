# What data Skinsense collects

A plain-language summary of what we gather from each marketplace, what it lets us show, and what we could add next. No code knowledge needed.

## The marketplaces

We collect from CSFloat, Skinport and market.csgo.com. We pull from all three once a day on the test environment. Production runs are started by hand for now.

## What we collect

| Data | What it means | CSFloat | Skinport | market.csgo.com |
|---|---|---|---|---|
| Item catalog | The list of every skin and its category (rifle, knife, sticker) | names only | yes | yes, preferred for categories |
| Daily price and supply | For each skin, each day: the cheapest price and how many are listed | yes | yes, plus highest, average and suggested price | yes |
| Individual listings | Each listing's price, wear (float) and pattern, for the skins we track | yes | no | yes |
| Sales | What actually sold, and for how much | no | stored, not processed yet | no |

All prices are converted to US dollars, so the marketplaces can be compared side by side. We also keep an untouched copy of every response, so new questions can be answered from data we already have.

## Limits to know

- **Individual listings only cover tracked skins.** Pulling listings is slow and rate-limited, so we choose which skins to follow. We can add more as users ask for them.
- **A listing we've seen may have sold since.** We record listings when we see them but don't yet mark when they disappear.
- **No sales data in the app yet.** Skinport's sales history is being stored, but not turned into daily figures.

## What we could add next

| Addition | Source | What it would give us |
|---|---|---|
| Daily sales history | CSFloat | About 5.5 years of daily average sale prices and counts per skin |
| Recent sales with details | CSFloat | The last 40 sales of each skin, with wear, pattern and CSFloat's own price estimate |
| Full game catalog | CSFloat | Every weapon, collection and rarity, even unlisted ones |
| Out-of-stock items | Skinport | Skins that sell but currently have no listings |
