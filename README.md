# CERTIFIED Cleveland menu browser

A fast, phone-first browser for the whole CERTIFIED Cleveland adult-use menu —
flower, pre-rolls, vapes, edibles, concentrates, beverages, tinctures and topicals.
One page, no build step, no login. Ships as a website and as an installable Android APK.

- **Web app:** <https://cleveland-flower-browser-s716el.freebuff.site>
- **APK download:** <https://cleveland-flower-browser-s716el.freebuff.site/CertifiedFlower.apk>
- **Repo:** <https://github.com/thatscorb98-create/certified-flower-browser>
- **Data:** `data/strains.json`, `data/strains.csv`, `data/meta.json`, `data/changes.json`
- **Scraper:** `scripts/scrape` → `scripts/scrape_menu.py` (whole rec menu + specials)
- **APK build:** `scripts/build_apk.sh`

## What it does

1. Lists **every** product on the rec menu, not just flower. Each row carries a
   `product_class`: Flower, Pre-Roll, Vape, Edible, Concentrate, Beverage,
   Tincture, Topical, Other.
2. **Shop by effect.** Tap Relaxed / Happy / Euphoric / Energetic / Focused /
   Creative / Sleepy / Hungry. Each product carries an `effects` score (0-100 per
   effect) built by the scraper from strain type, strain-name genetics, THC, CBD
   and total terpenes. The grid sorts by match and every tile shows a match %.
3. **Specials this week.** Live deals from the store specials page. Tap a deal to
   filter to the products that qualify.
4. **New this week.** `is_new` marks items first seen in the last 7 days, and
   `data/changes.json` records what the daily scrape added or removed.
5. Search, class chips, strain-type chips, on-sale/in-stock/new chips, brand,
   weight and price filters, and sort by $/g, price, THC, name or newest.

Effect scores are a **guide**, not a lab test. The store does not publish
per-terpene breakdowns, so we do not invent them: `terps` stays `null` and the
rating uses only the numbers the menu really has.

## Daily scrape + new products

`.github/workflows/daily.yml` runs `scripts/scrape_menu.py` every morning
(10:20 UTC ≈ 6:20 AM ET) and commits the new snapshot and `data/changes.json`.

- New product → new row, `first_seen` = today, `is_new` = true for 7 days.
- Product gone → `data/changes.json` `removed`.
- New special → `deals_added`; expired special → `deals_removed`.

The app does not need a new build to see it: on start it loads the bundled
snapshot, then fetches the newest copy from this repo
(`https://raw.githubusercontent.com/thatscorb98-create/certified-flower-browser/main/data/strains.json`)
and swaps it in when it is newer. Photos of brand-new products come from the
store CDN until the next APK/site build.

## The APK

`scripts/build_apk.sh` makes a signed, installable APK from `dist/`:

```bash
./scripts/build_apk.sh                 # -> build/CertifiedFlower.apk
```

The first run installs JDK 17 + Android SDK 34 into `/tmp/androidbuild`
(not the repo). Then: `aapt2` → `javac` → `d8` → `zipalign` → `apksigner`.
No Gradle, no AndroidX.

The APK is a thin WebView shell (`android/app/src/main/java/.../MainActivity.java`).
It serves the bundled site over a virtual `https://app.certified.local/` origin
from the APK assets, so `fetch("data/strains.json")` is same-origin and works
offline. Store links open in the real browser. minSdk 24, targetSdk 34.

Install on the phone: open the APK link above in Chrome, download it, then allow
"install unknown apps" for Chrome when Android asks.

## Publish the website

The build folder `dist/` is deployed to Freebuff Sites with `sites.manifest.json`
(a Worker that returns `env.ASSETS.fetch(request)`):

```bash
rm -rf dist && mkdir -p dist
cp index.html app.js styles.css dist/
cp -r data assets dist/
rm -f dist/data/image-index.json dist/data/photo-cache.json
printf 'export default { async fetch(r, env) { return env.ASSETS.fetch(r); } };\n' > dist/_worker.js
cp build/CertifiedFlower.apk dist/      # so the phone can download it
```

Static assets are capped at 25 MiB each, so photos are 480 px / quality 76
(~22 MB total) and the APK stays at ~21 MB.

## Run it locally

```bash
python3 -m http.server 3000      # from the repo root
# open http://localhost:3000
```

## Refresh the data by hand

```bash
./scripts/scrape
```

Makes its own `.venv`, installs `requirements.txt`, takes ~3 minutes. It reads
`__NEXT_DATA__` from `https://certifieddispensary.com/stores/certified-cleveland/products`
for the dispensary id, tax config and menu sections, then calls the Dutchie
GraphQL API the storefront itself uses (`FilteredProducts`, `pricingType: "rec"`)
with `curl_cffi` Chrome TLS impersonation, because Cloudflare blocks plain
clients. Every product is hydrated by id for the real store photo.

### Environment knobs

| Variable | Default | Meaning |
| --- | --- | --- |
| `REF_BUDGET_SECONDS` | `200` | Time budget for the reference-photo search. |

## Photos

The store has no bud photo for every SKU, so the script sorts each image into
three buckets and never invents a picture:

1. **Store photo** (`photo_kind: "store"`) — the image the store serves for that
   product, resized to 480 px in `assets/photos/store/<product-id>.jpg`.
2. **Reference photo** (`photo_kind: "reference"`) — a real photo of the same
   named strain from the store menu (another size), Wikimedia or Openverse, with
   the credit, licence and source URL stored. Caption says it is not this batch.
3. **No photo** (`photo_kind: "none"`) — an honest "no photo" tile.

Photos are derived data: they are git-ignored and re-downloaded by the daily job.

## Data notes

- Prices are **shelf prices** (adult-use). Ohio adds 10% excise + 8% sales tax.
- `original_price` / `discount_pct` come from the store's strike-through price.
- `in_stock` comes from the per-option quantity in `POSMetaData.children`.
- `badges` covers Staff Pick, New Drop, While Supplies Last and multi-buys.
- `thc_percent` where the menu gives a percent, `thc_mg` for edibles and drinks.
- `weight_g` and `price_per_gram` only where they mean something (flower, pre-roll).
- `product_url` points at the store's own product page.

## Repo layout

```
index.html app.js styles.css     the app (no bundler)
data/                            snapshot + diff (written by the scraper)
assets/photos/                   resized photos (git-ignored, rebuilt)
scripts/scrape_menu.py           whole-menu scraper
scripts/build_apk.sh             APK build
android/                         WebView shell sources
.github/workflows/daily.yml      daily scrape + commit
sites.manifest.json              website deploy manifest
```
