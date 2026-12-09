#!/usr/bin/env python3
"""
Scrape the CERTIFIED Cleveland (adult-use) menu and write:
  data/strains.json, data/strains.csv, data/meta.json, data/changes.json

Every rec product class is included (flower, pre-rolls, vapes, edibles and
drinks, concentrates, tinctures, topicals). Accessories and clothing are
skipped. Each record carries a product_class, THC in % or mg, deterministic
effect scores, a first_seen date and an is_new flag; changes.json holds the
day-over-day diff of products and specials.

How it works
------------
1. Loads the storefront flower page HTML. That page is a Next.js page that
   carries __NEXT_DATA__ (dispensary id, tax config, menu sections). Product
   cards are rendered on the client, so the HTML alone has no prices.
2. Calls the Dutchie GraphQL API that the storefront itself calls
   (https://api.dutchie.com/graphql) with the same FilteredProducts query the
   storefront uses. Cloudflare blocks plain clients, so requests use
   curl_cffi with Chrome TLS impersonation.
3. Follows pages (perPage 50) until totalPages is done, and also checks the
   /products/flower/<sub> URLs so subcategory pages stay covered.
4. HTML fallback: if the API path fails, the script parses product cards /
   __NEXT_DATA__ products out of the category HTML. If the store ever stops
   client-rendering, that path takes over automatically.
5. Photos: store photos are kept and hotlinked. An average-hash check flags
   images that are brand logos or shared placeholders. Those items get a real
   reference photo found through the Openverse CC image API, downloaded once
   into assets/photos/. Every supplied photo keeps its source URL and licence.
"""

import csv
import hashlib
import io
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import urljoin, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
PHOTO_DIR = os.path.join(ROOT, "assets", "photos")
STORE = "certified-cleveland"
BASE = "https://certifieddispensary.com"
CATEGORY_URL = f"{BASE}/stores/{STORE}/products/flower"
GRAPHQL_URL = "https://api.dutchie.com/graphql"
UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)
SUBCATEGORY_GUESSES = ["whole-flower", "premium", "smalls", "popcorn", "shake"]

# Storefront URL segment for each product class.
CLASS_ROUTES = {
    "Flower": "flower",
    "Pre-Roll": "pre-rolls",
    "Vape": "vaporizers",
    "Edible": "edibles",
    "Beverage": "edibles",
    "Concentrate": "concentrates",
    "Tincture": "tinctures",
    "Topical": "topicals",
    "Other": "products",
}
# Gear and clothing are not cannabis products; they are left out of the snapshot.
SKIP_TYPES = {"Accessories", "Apparel"}
DRINK_RE = re.compile(r"drink|beverage|soda|seltzer|\btea\b|coffee|juice|\bshot\b|lemonade|carbonated", re.I)

EFFECT_KEYS = ("relaxed", "happy", "euphoric", "energetic", "focused", "creative", "sleepy", "hungry")
BASE_EFFECTS = {
    "indica": {"relaxed": 62, "happy": 45, "euphoric": 35, "energetic": 15, "focused": 22, "creative": 22, "sleepy": 58, "hungry": 46},
    "sativa": {"relaxed": 28, "happy": 56, "euphoric": 50, "energetic": 62, "focused": 46, "creative": 46, "sleepy": 16, "hungry": 22},
    "hybrid": {"relaxed": 46, "happy": 50, "euphoric": 45, "energetic": 40, "focused": 36, "creative": 40, "sleepy": 32, "hungry": 36},
    "": {"relaxed": 36, "happy": 36, "euphoric": 34, "energetic": 32, "focused": 30, "creative": 30, "sleepy": 28, "hungry": 30},
}
# Strain-name and genetics cues. Each rule nudges the effect scores; nothing here
# claims lab data, it only reads the name the store itself prints.
EFFECT_NAME_RULES = [
    (re.compile(r"haze|durban|jack|green crack|piff|thai|malawi|tangie", re.I),
     {"energetic": 16, "focused": 11, "creative": 9}),
    (re.compile(r"kush|purp|granddaddy|northern lights|afghan|hindu|mazar|lavender", re.I),
     {"sleepy": 16, "relaxed": 13, "happy": 4}),
    (re.compile(r"cookies|cake|gelato|creme|creamy|dessert|biscotti|\bmac\b|zaza|sherb", re.I),
     {"happy": 12, "hungry": 10, "relaxed": 6}),
    (re.compile(r"lemon|citrus|orange|grapefruit|lime|tangerine|clementine", re.I),
     {"focused": 10, "happy": 8, "energetic": 6}),
    (re.compile(r"chem|diesel|\bog\b|gas|skunk|fuel|glue", re.I),
     {"euphoric": 11, "relaxed": 8}),
    (re.compile(r"runtz|candy|zushi|strawberry|blueberry|berry|cherry|grape|watermelon", re.I),
     {"happy": 11, "hungry": 6, "relaxed": 5}),
    (re.compile(r"mint|menthol|eucalyptus|pine|herbal", re.I),
     {"focused": 8, "creative": 4}),
    (re.compile(r"dream|blue dream|headband|trainwreck", re.I),
     {"euphoric": 9, "creative": 7}),
    (re.compile(r"sleep|night|dream|nap|insomnia", re.I),
     {"sleepy": 8, "relaxed": 6}),
]

# The exact FilteredProducts query the storefront sends. Kept in the repo so a
# refresh does not depend on parsing the JS bundle.
QUERY = """
query FilteredProducts($productsFilter: productsFilterInput!, $page: Int, $perPage: Int, $includeEnterpriseSpecials: Boolean = false) {
  filteredProducts(filter: $productsFilter, page: $page, perPage: $perPage, includeEnterpriseSpecials: $includeEnterpriseSpecials) {
    products {
      _id
      Name
      brandName
      brand { id name imageUrl }
      brandLogo
      type
      strainType
      THC
      THCContent { unit range }
      CBD
      CBDContent { unit range }
      totalTerpenes { unit range }
      weight
      Options
      Prices
      recPrices
      recSpecialPrices
      medicalPrices
      medicalSpecialPrices
      Image
      images { url description active }
      Status
      subcategory
      medicalOnly
      recOnly
      special
      productCardSpecials { id name description kind menuType startDate endDate }
      posDiscountNames
      collectionCardBadge { color title isExclusive }
      featured { current startTime endTime }
      cName
      createdAt
      updatedAt
      measurements { netWeight { unit values } }
      POSMetaData {
        activeBatchTags { tagId tagName }
        canonicalName
        canonicalCategory
        canonicalStrainId
        canonicalImgUrl
        canonicalBrandName
        children { option quantity quantityAvailable price recPrice medPrice canonicalEffectivePotencyMg }
      }
    }
    queryInfo { totalCount totalPages }
  }
}
"""


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


# ---------------------------------------------------------------- HTTP client
def make_session():
    try:
        from curl_cffi import requests as crequests
    except ImportError:
        sys.exit(
            "curl_cffi is missing. Run: python3 -m pip install -r requirements.txt"
        )
    return crequests


def fetch_html(url, session):
    r = session.get(
        url,
        impersonate="chrome124",
        timeout=45,
        headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"},
        allow_redirects=True,
    )
    return r.status_code, r.text


def gql(session, variables, tries=3):
    body = {
        "operationName": "FilteredProducts",
        "query": QUERY,
        "variables": variables,
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": sha256(QUERY)}},
    }
    last = None
    for attempt in range(tries):
        try:
            r = session.post(
                GRAPHQL_URL,
                json=body,
                impersonate="chrome124",
                timeout=60,
                headers={
                    "Origin": "https://dutchie.com",
                    "Referer": "https://dutchie.com/",
                    "apollographql-client-name": "marketplace",
                    "apollographql-client-version": "1",
                    "Content-Type": "application/json",
                },
            )
            data = r.json()
            if data.get("errors"):
                last = json.dumps(data["errors"])[:400]
                time.sleep(1.5 * (attempt + 1))
                continue
            return data["data"]["filteredProducts"]
        except Exception as exc:  # network / json problems
            last = str(exc)
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GraphQL failed: {last}")


SPECIALS_URL = f"{BASE}/stores/{STORE}/specials"
DEAL_WORDS = re.compile(r"%\s*off|\bfor \$|bogo|buy one|save up to|deal", re.I)


def parse_deals(session, html, products, dispensary_id=None):
    """Read the store's specials page. Each deal is a menu section with a label,
    a schedule and a collection id; the collection gives the qualifying items."""
    next_data = parse_next_data(html)
    state = next_data.get("props", {}).get("pageProps", {}).get("initialApolloState", {}) or {}
    sections = []
    for key, value in state.items():
        if not key.startswith("MenuSection:") or not isinstance(value, dict):
            continue
        label = (value.get("label") or "").strip()
        if not label or not DEAL_WORDS.search(label):
            continue
        if not value.get("collectionId"):
            continue
        sched = value.get("collectionSchedule") or {}
        days = []
        for ref in sched.get("timeRanges") or []:
            tr = state.get(ref.get("__ref")) or {}
            if tr.get("dayOfWeek") is not None:
                days.append(tr["dayOfWeek"])
        sections.append(
            {
                "label": label,
                "collection_id": value["collectionId"],
                "start": sched.get("startDate"),
                "end": sched.get("endDate"),
                "days": sorted(set(days)),
            }
        )
    links = sorted(set(re.findall(r"/specials/(sale|offer)/(\d+)", html)))
    deals = []
    seen = set()
    for section in sections:
        if section["label"].lower() in seen:
            continue
        seen.add(section["label"].lower())
        ids = set()
        try:
            filters = {
                "dispensaryId": dispensary_id
                or (products[0].get("DispensaryID") if products else None),
                "Status": "Active",
                "collectionId": section["collection_id"],
            }
            page = 0
            pages = 1
            while page < pages:
                result = gql(
                    session,
                    {"productsFilter": filters, "page": page, "perPage": 50},
                    tries=1,
                )
                pages = (result.get("queryInfo") or {}).get("totalPages") or 1
                ids |= {p.get("_id") for p in (result.get("products") or [])}
                page += 1
                if page < pages:
                    time.sleep(0.3)
        except Exception:
            pass
        menu_ids = [p.get("_id") for p in products if p.get("_id") in ids]
        deals.append(
            {
                "label": section["label"],
                "start": section["start"],
                "end": section["end"],
                "days": section["days"],
                "collection_id": section["collection_id"],
                "product_ids": menu_ids,
                "count": len(menu_ids),
            }
        )
    return deals, [f"{kind}/{num}" for kind, num in links]


def match_deal_products(deal, records):
    """Match a deal label to menu items by brand name, weight, deal text or
    storewide scope. Used when the collection lookup returns nothing."""
    label = deal["label"]
    low = label.lower()
    ids = set(deal.get("product_ids") or [])
    if ids:
        return ids
    brands = {r["brand"] for r in records if r.get("brand")}
    named = [b for b in brands if b and b.lower().split()[0] in low]
    weight = re.search(r"(\d+(?:\.\d+)?)\s*g\b", low)
    price_deal = re.search(r"\d+\s*for\s*\$\d+", low)
    for rec in records:
        if named and rec.get("brand") in named:
            ids.add(rec["id"])
        elif weight and rec.get("weight_g") and abs(rec["weight_g"] - float(weight.group(1))) < 0.6:
            ids.add(rec["id"])
        elif price_deal and price_deal.group(0).replace(" ", "") in (rec.get("deal_text") or "").lower().replace(" ", ""):
            ids.add(rec["id"])
        elif "storewide" in low:
            ids.add(rec["id"])
    return ids


def hydrate_images(session, products, dispensary_id, chunk=40):
    """The category listing omits product images; a productIds lookup returns
    them. Merge the full records back in so every card can use the store photo."""
    ids = [p.get("_id") for p in products if p.get("_id")]
    found = {}
    batches = [ids[i:i + chunk] for i in range(0, len(ids), chunk)]
    for number, batch in enumerate(batches, 1):
        try:
            result = gql(
                session,
                {
                    "productsFilter": {
                        "dispensaryId": dispensary_id,
                        "Status": "Active",
                        "productIds": batch,
                    },
                    "page": 0,
                    "perPage": chunk,
                },
            )
        except Exception as exc:
            print(f"     batch {number}/{len(batches)} failed: {exc}")
            continue
        for prod in result.get("products") or []:
            found[prod.get("_id")] = prod
        time.sleep(0.25)
    merged = 0
    for prod in products:
        full = found.get(prod.get("_id"))
        if not full:
            continue
        for key in ("Image", "images", "POSMetaData"):
            if full.get(key):
                prod[key] = full[key]
                merged += 1
    print(f"     hydrated images for {len(found)}/{len(products)} products")
    return products


# ------------------------------------------------------------ page primitives
def parse_next_data(html):
    m = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        html,
        re.S,
    )
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return {}


def store_context(html):
    next_data = parse_next_data(html)
    state = (
        next_data.get("props", {}).get("pageProps", {}).get("initialApolloState", {})
    )
    dispensary = None
    for key, value in state.items():
        if key.startswith("Dispensaries:") and isinstance(value, dict):
            dispensary = value
            break
    taxes = []
    for key, value in state.items():
        if key.startswith("Dispensaries_TaxConfig_Tax") and isinstance(value, dict):
            taxes.append(
                {
                    "name": value.get("name"),
                    "type": value.get("type"),
                    "rate": value.get("rate"),
                    "recreational": value.get("recreational"),
                }
            )
    sections = []
    for key, value in state.items():
        if key.startswith("MenuSection:") and isinstance(value, dict):
            sections.append(
                {
                    "label": value.get("label"),
                    "type": value.get("sectionType"),
                    "collectionId": value.get("collectionId"),
                }
            )
    return next_data, dispensary, taxes, sections


def find_subcategory_links(html):
    links = set()
    for path in re.findall(r"/products/flower/([a-z0-9][a-z0-9-]*)", html):
        if path in ("whole-flower", "premium", "smalls") or path not in (
            "flower",
        ):
            links.add(path)
    return sorted(links)


def html_fallback_products(html):
    """Last-resort parse of product cards when the API is unreachable."""
    out = []
    next_data = parse_next_data(html)
    state = (
        next_data.get("props", {}).get("pageProps", {}).get("initialApolloState", {})
        or {}
    )
    for key, value in state.items():
        if isinstance(value, dict) and value.get("__typename") == "Products":
            out.append(value)
    # Cards, if the page ever renders them server side.
    for card in re.findall(r'<a[^>]+href="([^"]*/products/flower/[^"]+)"[^>]*>(.*?)</a>', html, re.S):
        href, inner = card
        text = re.sub(r"<[^>]+>", " ", inner)
        name = re.search(r'data-testid="product-name"[^>]*>([^<]+)<', inner)
        price = re.search(r"\$([0-9]+\.[0-9]{2})", text)
        if name:
            out.append(
                {
                    "_id": href.rsplit("/", 1)[-1],
                    "Name": name.group(1).strip(),
                    "cName": href.rsplit("/", 1)[-1],
                    "Prices": [float(price.group(1))] if price else [],
                    "_html_fallback": True,
                }
            )
    return out


# ------------------------------------------------------------------ normalize
LINE_PATTERNS = [
    (r"\brough cut\b", "Rough Cut"),
    (r"\bsmalls?\b", "Smalls"),
    (r"\bpopcorn\b", "Popcorn"),
    (r"\bshake\b", "Shake"),
    (r"\bpremium\b", "Premium"),
    (r"\bbigs?\b", "Bigs"),
    (r"\bselect\b", "Select"),
    (r"\bwhole flower\b", "Whole Flower"),
    (r"\bground\b", "Ground"),
    (r"\bpre-?roll", "Pre-Roll"),
    (r"\bdugout\b", "Dugout"),
]


def clean_strain(name, canonical=None):
    raw = canonical or name or ""
    base = raw.split("|")[0].strip()
    base = re.sub(r"\b\d+(\.\d+)?\s*(g|oz)\b.*$", "", base, flags=re.I).strip()
    base = re.sub(r"\s+", " ", base)
    return base


def product_line(name, canonical_category=None):
    text = f"{name or ''} {canonical_category or ''}".lower()
    for pattern, label in LINE_PATTERNS:
        if re.search(pattern, text):
            return label
    if canonical_category and "|" in canonical_category:
        tail = canonical_category.split("|")[-1].strip()
        if len(tail) >= 4 and tail.lower() not in ("hash", "ice"):
            return tail
    return "Flower"


def parse_weight_g(option, measurements=None):
    if option:
        m = re.match(r"\s*([0-9]+(?:\.[0-9]+)?)\s*(g|mg|oz)\b", option, re.I)
        if m:
            value = float(m.group(1))
            unit = m.group(2).lower()
            if unit == "mg":
                return round(value / 1000, 3)
            if unit == "oz":
                return round(value * 28.3495, 3)
            return value
    if measurements:
        net = measurements.get("netWeight") or {}
        values = net.get("values") or []
        if values:
            value = float(values[0])
            return round(value / 1000, 3) if net.get("unit") == "MILLIGRAMS" else value
    return None


def range_value(content):
    if not content:
        return None
    values = [v for v in (content.get("range") or []) if isinstance(v, (int, float))]
    if not values:
        return None
    return values[-1]


def badge_list(product, staff_pick_ids, new_drop_ids):
    badges = []
    if product.get("collectionCardBadge"):
        title = product["collectionCardBadge"].get("title")
        if title:
            badges.append(title)
    if product.get("featured") and product["featured"].get("current"):
        badges.append("Featured")
    pid = product.get("_id")
    if pid in staff_pick_ids:
        badges.append("Staff Pick")
    if pid in new_drop_ids:
        badges.append("New Drop")
    for tag in (product.get("POSMetaData") or {}).get("activeBatchTags") or []:
        name = (tag.get("tagName") or "").strip()
        if not name:
            continue
        if re.search(r"while supplies last|limited|clearance|last chance", name, re.I):
            badges.append("While Supplies Last")
        elif re.search(r"\d+\s*for\s*\$|\bbogo\b|buy one", name, re.I):
            deal = re.sub(r"\s*ST\b.*$", "", name).strip()
            if deal and deal not in badges:
                badges.append(deal)
    deduped = []
    for b in badges:
        if b and b not in deduped:
            deduped.append(b)
    return deduped


def deal_texts(product):
    out = []
    for special in product.get("productCardSpecials") or []:
        name = (special.get("name") or "").strip()
        if name:
            out.append(name)
    for name in product.get("posDiscountNames") or []:
        name = (name or "").strip()
        if name and name not in out:
            out.append(name)
    for tag in (product.get("POSMetaData") or {}).get("activeBatchTags") or []:
        name = re.sub(r"\s*ST\b.*$", "", (tag.get("tagName") or "")).strip()
        if name and name not in out and re.search(r"\$|%|for", name):
            out.append(name)
    return out[:6]


def build_options(product):
    options_raw = product.get("Options") or product.get("rawOptions") or []
    prices = product.get("recPrices") or product.get("Prices") or []
    specials = product.get("recSpecialPrices") or []
    medical = product.get("medicalPrices") or []
    children = (product.get("POSMetaData") or {}).get("children") or []
    stock_by_option = {}
    for child in children:
        option = child.get("option")
        if option:
            qty = child.get("quantityAvailable")
            if qty is None:
                qty = child.get("quantity")
            stock_by_option[option] = (stock_by_option.get(option) or 0) + int(qty or 0)
    rows = []
    for index, option in enumerate(options_raw):
        shelf = prices[index] if index < len(prices) else (prices[0] if prices else None)
        discounted = specials[index] if index < len(specials) else None
        med = medical[index] if index < len(medical) else None
        current = discounted if discounted and shelf and discounted < shelf else shelf
        rows.append(
            {
                "option": option,
                "weight_g": parse_weight_g(option, product.get("measurements")),
                "shelf_price": shelf,
                "sale_price": current,
                "original_price": shelf if (discounted and shelf and discounted < shelf) else None,
                "medical_price": med,
                "in_stock": stock_by_option.get(option, 0) > 0,
                "quantity": stock_by_option.get(option, 0),
            }
        )
    if not rows:
        shelf = prices[0] if prices else None
        discounted = specials[0] if specials else None
        rows.append(
            {
                "option": None,
                "weight_g": parse_weight_g(None, product.get("measurements")),
                "shelf_price": shelf,
                "sale_price": discounted if discounted else shelf,
                "original_price": shelf if discounted and shelf and discounted < shelf else None,
                "medical_price": medical[0] if medical else None,
                "in_stock": bool((product.get("Status") == "Active")),
                "quantity": None,
            }
        )
    return rows


def normalize(product, ctx):
    options = build_options(product)
    in_stock_options = [o for o in options if o["in_stock"]]
    chosen = None
    if in_stock_options:
        chosen = sorted(in_stock_options, key=lambda o: (o["sale_price"] or 1e9))[0]
    else:
        chosen = sorted(options, key=lambda o: (o["sale_price"] or 1e9))[0]

    pclass = classify(product)
    price = chosen["sale_price"]
    original = chosen["original_price"]
    weight = chosen["weight_g"]
    # Weight and $/g only mean something for smokable goods.
    if pclass in ("Vape", "Edible", "Beverage", "Tincture", "Topical", "Other"):
        weight = None
    per_gram = round(price / weight, 2) if price and weight and pclass in ("Flower", "Pre-Roll") else None
    discount_pct = (
        round((1 - price / original) * 100, 1) if price and original and original > price else None
    )
    thc_content = product.get("THCContent") or {}
    thc_mg = potency_mg(product, chosen["option"])
    if (thc_content.get("unit") or "").upper() == "MILLIGRAMS":
        thc = None
    else:
        thc = range_value(thc_content)
        if thc is None and isinstance(product.get("THC"), (int, float)):
            thc = float(product["THC"])
        if thc is not None:
            thc_mg = None
    cbd_content = product.get("CBDContent") or {}
    cbd_mg = cbd_mg_value(product, chosen["option"])
    cbd = None if (cbd_content.get("unit") or "").upper() == "MILLIGRAMS" else range_value(cbd_content)
    terps = range_value(product.get("totalTerpenes"))
    cname = product.get("cName") or re.sub(r"[^a-z0-9]+", "-", (product.get("Name") or "").lower()).strip("-")
    image = product.get("Image")
    if not image:
        for img in product.get("images") or []:
            if img.get("active") and img.get("url"):
                image = img["url"]
                break
    pos_image = (product.get("POSMetaData") or {}).get("canonicalImgUrl")
    if not image:
        image = pos_image
    name = product.get("Name") or ""
    canonical = (product.get("POSMetaData") or {}).get("canonicalName")
    canonical_category = (product.get("POSMetaData") or {}).get("canonicalCategory")
    if pclass == "Flower":
        line = product_line(name, canonical_category)
    else:
        line = canonical_category or product.get("subcategory") or pclass
    now = ctx.get("now") or datetime.now(timezone.utc)
    pid = product.get("_id")
    prev_first = (ctx.get("first_seen") or {}).get(pid)
    if prev_first:
        first_seen = prev_first
    elif pid and pid in (ctx.get("prev_ids") or set()):
        first_seen = ctx.get("baseline_date") or now.date().isoformat()
    else:
        first_seen = now.date().isoformat()
    try:
        fresh_days = (now.date() - datetime.fromisoformat(first_seen[:10]).date()).days
    except ValueError:
        fresh_days = 99
    # A baseline snapshot (before first_seen existed) never flags its own items.
    is_new = (not ctx.get("baseline")) and fresh_days < 7 and (not pid or pid not in (ctx.get("prev_ids") or set()))
    record = {
        "id": product.get("_id") or product.get("id"),
        "strain": clean_strain(name, canonical),
        "name_on_menu": name,
        "brand": product.get("brandName") or (product.get("brand") or {}).get("name") or (product.get("POSMetaData") or {}).get("canonicalBrandName"),
        "product_line": line,
        "strain_type": (product.get("strainType") or product.get("type") or "").strip() or None,
        "thc_percent": thc,
        "cbd_percent": cbd,
        "terpenes_percent": terps,
        "weight_g": weight,
        "option": chosen["option"],
        "price": price,
        "original_price": original,
        "discount_pct": discount_pct,
        "price_per_gram": per_gram,
        "medical_price": chosen["medical_price"],
        "in_stock": bool(in_stock_options) or bool(product.get("_html_fallback")),
        "quantity": chosen["quantity"],
        "badges": badge_list(product, ctx["staff_picks"], ctx["new_drops"]),
        "deal_text": " \u00b7 ".join(deal_texts(product)),
        "image_url": image,
        "product_url": f"{BASE}/stores/{STORE}/products/{CLASS_ROUTES.get(pclass, 'products')}/{cname}",
        "category": "Flower" if pclass == "Flower" else (product.get("type") or "Other"),
        "subcategory": (product.get("POSMetaData") or {}).get("canonicalCategory") or product.get("subcategory"),
        "medical_only": bool(product.get("medicalOnly")),
        "rec_only": bool(product.get("recOnly")),
        "created_at": product.get("createdAt"),
        "updated_at": product.get("updatedAt"),
        "options": options,
        "photo_kind": "store" if image else "none",
        "photo_source_url": None,
        "photo_credit": None,
        "photo_license": None,
        "product_class": pclass,
        "thc_mg": thc_mg,
        "cbd_mg": cbd_mg,
        "terps": None,
        "first_seen": first_seen,
        "is_new": is_new,
    }
    effects = effects_for(record)
    record["effects"] = effects
    record["effect_note"] = effect_note_for(record, effects)
    return record


def fetch_bytes(session, url):
    try:
        r = session.get(url, impersonate="chrome124", timeout=45)
        if r.status_code == 200 and len(r.content) > 3000:
            return r.content
    except Exception:
        pass
    return None


def content_hash(data):
    """Exact content fingerprint. A 16x16 average hash groups different bud
    photos together, so duplicates are detected by identical bytes instead."""
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(data))
        size = img.size
        return hashlib.sha256(data).hexdigest(), size
    except Exception:
        return None, None


def ahash_bytes(data):
    return content_hash(data)


def hamming(a, b):
    if not a or not b:
        return 99
    return sum(1 for x, y in zip(a, b) if x != y)


def store_image_path(rec):
    return os.path.join("assets", "photos", "store", f"{rec['id']}.jpg")


def save_store_image(data, rec):
    """Resize the store image once so the grid stays fast on a phone."""
    from PIL import Image

    os.makedirs(os.path.join(PHOTO_DIR, "store"), exist_ok=True)
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img.thumbnail((480, 480))
        out = os.path.join(ROOT, store_image_path(rec))
        img.save(out, "JPEG", quality=76, optimize=True, progressive=True)
        rec["image_local"] = store_image_path(rec).replace(os.sep, "/")
    except Exception:
        rec["image_local"] = None


IMAGE_INDEX_PATH = os.path.join(DATA_DIR, "image-index.json")


def flag_generic_photos(session, records, workers=14):
    """Download each store image once, keep a local resized copy, and flag
    brand graphics that the store reuses across many strains."""
    from concurrent.futures import ThreadPoolExecutor

    index = {}
    if os.path.exists(IMAGE_INDEX_PATH):
        try:
            index = json.load(open(IMAGE_INDEX_PATH))
        except json.JSONDecodeError:
            index = {}
    os.makedirs(os.path.join(PHOTO_DIR, "store"), exist_ok=True)

    todo = []
    for rec in records:
        url = rec.get("image_url")
        if not url:
            rec["photo_kind"] = "none"
            continue
        cached = index.get(url) or {}
        local = store_image_path(rec)
        if cached.get("hash") and os.path.exists(os.path.join(ROOT, local)):
            rec["image_local"] = local.replace(os.sep, "/")
            rec["_img_hash"] = cached["hash"]
            rec["_img_size"] = tuple(cached.get("size") or (0, 0))
        else:
            todo.append(rec)

    def work(rec):
        data = fetch_bytes(session, rec["image_url"])
        if not data:
            return rec, None
        h, size = ahash_bytes(data)
        save_store_image(data, rec)
        return rec, {"hash": h, "size": list(size or (0, 0))}

    if todo:
        print(f"     downloading {len(todo)} new store images ({len(records) - len(todo)} cached)")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for rec, info in pool.map(work, todo):
                if info and info.get("hash"):
                    index[rec["image_url"]] = info
                    rec["_img_hash"] = info["hash"]
                    rec["_img_size"] = tuple(info["size"])
                elif not info:
                    rec["photo_kind"] = "none"
        json.dump(index, open(IMAGE_INDEX_PATH, "w"))

    by_hash = {}
    for rec in records:
        h = rec.get("_img_hash")
        if h:
            by_hash.setdefault(h, set()).add(rec["strain"].lower())

    for rec in records:
        if rec["photo_kind"] == "none":
            continue
        h = rec.get("_img_hash")
        if not h:
            rec["photo_kind"] = "none"
            rec["image_local"] = None
            continue
        size = rec.get("_img_size") or (0, 0)
        shared = len(by_hash.get(h, set()))
        tiny = bool(size[0] and (size[0] < 220 or size[1] < 220))
        # 8+ different strains on one image means it is a brand graphic, not bud.
        rec["photo_kind"] = "generic" if (tiny or shared >= 8) else "store"
        if rec["photo_kind"] != "store":
            rec["image_local"] = None
    return index


# --- reference photos: CC sources that allow download -----------------------
WIKI_UA = "ClevelandFlowerBrowser/1.0 (menu snapshot tool; contact: corbin@example.com)"
REFERENCE_BAD = re.compile(
    r"logo|mascot|cartoon|illustration|drawing|artwork|poster|label|packag|box|jar|bottle|seed|"
    r"t-shirt|shirt|sticker|sign|store|dispensar|menu|price|sale|icon|clipart|vector|render|"
    r"cake|cookie|gummy|edible|tattoo|painting|graffiti|mural|map|chart|diagram",
    re.I,
)
REFERENCE_GOOD = re.compile(
    r"cannabis|marijuana|weed|bud|nug|flower|strain|plant|grow|macro|trichome|hemp", re.I
)


def wikimedia_photo(strain):
    """Search Wikimedia Commons for a photo of this named strain."""
    import urllib.parse
    import urllib.request

    def search(query, limit=12):
        url = (
            "https://commons.wikimedia.org/w/api.php?action=query&format=json"
            "&generator=search&gsrnamespace=6"
            f"&gsrsearch={urllib.parse.quote(query)}&gsrlimit={limit}"
            "&prop=imageinfo&iiprop=url|extmetadata|size&iiurlwidth=900"
        )
        req = urllib.request.Request(url, headers={"User-Agent": WIKI_UA})
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read().decode())

    tokens = [t for t in re.split(r"[^A-Za-z]+", strain) if len(t) > 2]
    variants = [
        f'"{strain}" cannabis',
        f"{strain} cannabis bud",
    ]
    for query in variants:
        try:
            data = search(query)
        except Exception:
            continue
        pages = (data.get("query") or {}).get("pages") or {}
        candidates = []
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}
            title = page.get("title") or ""
            description = (meta.get("ImageDescription") or {}).get("value") or ""
            text = f"{title} {description}"
            if REFERENCE_BAD.search(text):
                continue
            if not REFERENCE_GOOD.search(text):
                continue
            if tokens and not any(t.lower() in title.lower() for t in tokens):
                continue
            width = info.get("width") or 0
            height = info.get("height") or 0
            if width < 600 or height < 400:
                continue
            candidates.append(
                {
                    "title": title,
                    "thumb": info.get("thumburl") or info.get("url"),
                    "page": "https://commons.wikimedia.org/wiki/"
                    + urllib.parse.quote(title.replace(" ", "_")),
                    "artist": re.sub(
                        r"<[^>]+>", "", (meta.get("Artist") or {}).get("value") or ""
                    ).strip(),
                    "license": (meta.get("LicenseShortName") or {}).get("value") or "",
                    "score": min(width, 1600) - abs(width - height * 1.4),
                }
            )
        if candidates:
            candidates.sort(key=lambda c: c["score"], reverse=True)
            return candidates[0]
    return None


OPENVERSE_STATE = {"blocked": False, "last": 0.0}


def openverse_photo(strain):
    """Fallback CC photo search via Openverse."""
    import urllib.parse
    import urllib.request

    if OPENVERSE_STATE["blocked"]:
        return None
    time.sleep(max(0.0, 3.0 - (time.time() - OPENVERSE_STATE["last"])))
    OPENVERSE_STATE["last"] = time.time()
    url = (
        "https://api.openverse.org/v1/images/?q="
        + urllib.parse.quote(f'"{strain}" cannabis bud')
        + "&license_type=all-cc&page_size=15"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": WIKI_UA})
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode())
    except Exception as exc:
        if "429" in str(exc):
            OPENVERSE_STATE["blocked"] = True
        return None
    tokens = [t for t in re.split(r"[^A-Za-z]+", strain) if len(t) > 2]
    for item in data.get("results", []):
        text = " ".join(str(item.get(k) or "") for k in ("title", "description", "tags"))
        if REFERENCE_BAD.search(text):
            continue
        if not REFERENCE_GOOD.search(text):
            continue
        if tokens and not any(t.lower() in text.lower() for t in tokens):
            continue
        width = item.get("width") or 0
        height = item.get("height") or 0
        if width and height and (width < 600 or height < 400):
            continue
        return {
            "thumb": item.get("url"),
            "page": item.get("foreign_landing_url") or item.get("url"),
            "artist": item.get("creator") or "",
            "license": (item.get("license") or "").upper()
            + (
                " " + str(item.get("license_version"))
                if item.get("license_version")
                else ""
            ),
            "title": item.get("title") or "",
        }
    return None


def save_reference_photo(data, rec):
    from PIL import Image

    slug = re.sub(r"[^a-z0-9]+", "-", f"{rec['strain']}-{rec['id'][:6]}".lower()).strip("-")
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img.thumbnail((480, 480))
        os.makedirs(PHOTO_DIR, exist_ok=True)
        path = os.path.join(PHOTO_DIR, f"{slug}.jpg")
        img.save(path, "JPEG", quality=76, optimize=True, progressive=True)
        return f"assets/photos/{slug}.jpg"
    except Exception:
        return None


def bud_score(path):
    """Rough check for a real bud photo: texture plus green/brown colour.
    Flat brand logos and plain packaging score low."""
    try:
        from PIL import Image, ImageFilter

        img = Image.open(path).convert("RGB").resize((128, 128))
        hsv = img.convert("HSV")
        pixels = list(hsv.getdata())
        green = sum(1 for h, s, v in pixels if 15 <= h <= 110 and s > 40 and 20 < v < 250) / len(pixels)
        edges = img.convert("L").filter(ImageFilter.FIND_EDGES)
        edge = sum(edges.getdata()) / len(edges.getdata()) / 255
        return edge * (0.25 + green)
    except Exception:
        return 0.0


def prefer_bud_photos(records):
    """When a product shows a flat brand logo but the same strain has a real
    bud photo in another size, use the bud photo."""
    best = {}
    for rec in records:
        local = rec.get("image_local")
        if not local:
            continue
        rec["_score"] = bud_score(os.path.join(ROOT, local))
        key = rec["strain"].lower()
        if key not in best or rec["_score"] > best[key]["_score"]:
            best[key] = rec
    swapped = 0
    for rec in records:
        score = rec.get("_score")
        if score is None or score >= 0.03:
            continue
        candidate = best.get(rec["strain"].lower())
        if not candidate or candidate is rec or candidate.get("_score", 0) < score * 1.8:
            continue
        rec["store_image_url"] = rec.get("image_url")
        rec["image_url"] = candidate.get("image_url")
        rec["image_local"] = candidate.get("image_local")
        rec["photo_kind"] = "reference"
        rec["photo_source_url"] = candidate.get("product_url")
        rec["photo_credit"] = "CERTIFIED Cleveland menu photo of the same strain, other size"
        rec["photo_license"] = "Store menu photo"
        rec["photo_caption"] = "reference photo of this strain \u2014 not this exact batch"
        swapped += 1
    print(f"     swapped {swapped} flat brand images for a real bud photo of the same strain")
    return swapped


def borrow_sibling_photos(records):
    """If the store uses a brand graphic for one size of a strain but a real bud
    photo for another size, reuse the real photo (same strain, same store)."""
    by_strain = {}
    for rec in records:
        if rec["photo_kind"] == "store" and rec.get("image_local"):
            by_strain.setdefault(rec["strain"].lower(), rec)
    borrowed = 0
    for rec in records:
        if rec["photo_kind"] not in ("generic", "none"):
            continue
        sibling = by_strain.get(rec["strain"].lower())
        if not sibling or sibling["id"] == rec["id"]:
            continue
        rec["store_image_url"] = rec.get("image_url")
        rec["image_url"] = sibling.get("image_url")
        rec["image_local"] = sibling.get("image_local")
        rec["photo_kind"] = "reference"
        rec["photo_source_url"] = sibling.get("product_url")
        rec["photo_credit"] = "CERTIFIED Cleveland menu photo of the same strain, other size"
        rec["photo_license"] = "Store menu photo"
        rec["photo_caption"] = "reference photo of this strain \u2014 not this exact batch"
        borrowed += 1
    print(f"     borrowed {borrowed} same-strain store photos")
    return borrowed


def attach_reference_photos(session, records, cache_path):
    cache = {}
    if os.path.exists(cache_path):
        try:
            cache = json.load(open(cache_path))
        except json.JSONDecodeError:
            cache = {}
    need = [r for r in records if r["photo_kind"] in ("none", "generic")]
    print(f"     reference photos needed: {len(need)}")
    budget = float(os.environ.get("REF_BUDGET_SECONDS", "200"))
    started = time.time()
    resolved = 0
    skipped = 0
    for index, rec in enumerate(need, 1):
        if time.time() - started > budget:
            rec["photo_kind"] = "none"
            rec["image_url"] = None
            rec["image_local"] = None
            skipped += 1
            continue
        key = rec["strain"].lower()
        item = cache.get(key)
        if item == "NONE":
            item = None
        if item is None and key not in cache:
            item = wikimedia_photo(rec["strain"]) or openverse_photo(rec["strain"])
            cache[key] = item if item else "NONE"
        if not item:
            rec["photo_kind"] = "none"
            rec["image_url"] = None
            rec["image_local"] = None
            continue
        data = fetch_bytes(session, item["thumb"])
        local = save_reference_photo(data, rec) if data else None
        if not local:
            rec["photo_kind"] = "none"
            rec["image_url"] = None
            rec["image_local"] = None
            continue
        rec["photo_kind"] = "reference"
        rec["store_image_url"] = rec.get("image_url")
        rec["image_url"] = local
        rec["image_local"] = local
        rec["photo_source_url"] = item.get("page")
        rec["photo_credit"] = item.get("artist") or "Unknown"
        rec["photo_license"] = item.get("license") or ""
        rec["photo_caption"] = "reference photo of this strain \u2014 not this exact batch"
        resolved += 1
        if index % 15 == 0:
            print(f"     ... {index}/{len(need)}  resolved {resolved}")
    json.dump(cache, open(cache_path, "w"), indent=1)
    print(f"     reference photos resolved: {resolved}/{len(need)} (left for next run: {skipped})")
    return resolved


def classify(product):
    """Map the store's Dutchie type + subcategory to one product class."""
    raw = (product.get("type") or "").strip()
    canon = (product.get("POSMetaData") or {}).get("canonicalCategory") or ""
    sub = product.get("subcategory") or ""
    if raw == "Flower":
        return "Flower"
    if raw == "Pre-Rolls":
        return "Pre-Roll"
    if raw == "Vaporizers":
        return "Vape"
    if raw == "Concentrate":
        return "Concentrate"
    if raw == "Tincture":
        return "Tincture"
    if raw == "Topicals":
        return "Topical"
    if raw == "Edible":
        return "Beverage" if DRINK_RE.search(f"{canon} {sub}") else "Edible"
    return "Other"


def potency_mg(product, option=None):
    """THC in milligrams, only when the menu states it in mg."""
    content = product.get("THCContent") or {}
    if (content.get("unit") or "").upper() == "MILLIGRAMS":
        value = range_value(content)
        if value:
            return round(float(value), 1)
    text = f"{product.get('Name') or ''} {option or ''}"
    m = re.search(r"(\d+(?:\.\d+)?)\s*mg\b", text, re.I)
    return float(m.group(1)) if m else None


def cbd_mg_value(product, option=None):
    content = product.get("CBDContent") or {}
    if (content.get("unit") or "").upper() == "MILLIGRAMS":
        value = range_value(content)
        if value:
            return round(float(value), 1)
    m = re.search(r"(\d+(?:\.\d+)?)\s*mg\s*cbd|cbd\s*(\d+(?:\.\d+)?)\s*mg", f"{product.get('Name') or ''} {option or ''}", re.I)
    if m:
        return float(m.group(1) or m.group(2))
    return None


def effects_for(rec):
    """Deterministic effect scores (0-100) from type, name cues, THC, CBD and
    total terpenes. No invented lab data: every input is a field on the record."""
    strain_type = (rec.get("strain_type") or "").lower()
    base_key = "indica" if strain_type.startswith("indica") else (
        "sativa" if strain_type.startswith("sativa") else (
            "hybrid" if strain_type.startswith("hybrid") else ""))
    scores = dict(BASE_EFFECTS[base_key])
    text = f"{rec.get('strain') or ''} {rec.get('product_line') or ''}"
    for pattern, delta in EFFECT_NAME_RULES:
        if pattern.search(text):
            for key, value in delta.items():
                scores[key] = scores.get(key, 0) + value
    thc = rec.get("thc_percent")
    if thc is None and rec.get("thc_mg"):
        thc = min(60.0, float(rec["thc_mg"]) / 5.0)
    if thc is not None:
        if thc >= 26:
            for key in ("relaxed", "sleepy", "euphoric"):
                scores[key] += 8
        elif thc >= 20:
            for key in ("relaxed", "euphoric"):
                scores[key] += 5
        elif thc <= 15:
            scores["focused"] += 4
            scores["energetic"] += 3
    terps = rec.get("terpenes_percent")
    if terps:
        boost = 6 if terps >= 2 else 4 if terps >= 1 else 2
        scores["happy"] += boost
        scores["creative"] += boost
        scores["euphoric"] += boost // 2
    cbd = rec.get("cbd_percent") or rec.get("cbd_mg")
    if cbd:
        scores["relaxed"] += 6
        scores["sleepy"] += 3
    # A vape or concentrate hits harder per gram, an edible comes on slower.
    pclass = rec.get("product_class")
    if pclass in ("Concentrate", "Vape"):
        scores["euphoric"] += 4
    elif pclass in ("Edible", "Beverage", "Tincture"):
        scores["relaxed"] += 4
        scores["happy"] += 2
    return {key: max(0, min(100, int(round(scores.get(key, 0))))) for key in EFFECT_KEYS}


def effect_note_for(rec, effects):
    """One honest line built only from fields this record actually has."""
    parts = []
    stype = (rec.get("strain_type") or "").strip()
    if stype:
        parts.append(f"{stype}-leaning")
    top = sorted(effects.items(), key=lambda kv: (-kv[1], kv[0]))[:2]
    if top:
        parts.append("scores highest for " + " and ".join(k for k, _ in top))
    if rec.get("thc_percent") is not None:
        parts.append(f"{rec['thc_percent']:.1f}% THC")
    elif rec.get("thc_mg"):
        parts.append(f"{rec['thc_mg']:g} mg THC")
    if rec.get("cbd_percent"):
        parts.append(f"{rec['cbd_percent']:.1f}% CBD")
    elif rec.get("cbd_mg"):
        parts.append(f"{rec['cbd_mg']:g} mg CBD")
    if rec.get("terpenes_percent"):
        parts.append(f"{rec['terpenes_percent']:.2f}% total terpenes")
    if not parts:
        parts.append("No potency data on this listing")
    return " \u00b7 ".join(parts)


def load_previous():
    """Read the last snapshot so a record keeps its first_seen date. A snapshot
    from before first_seen existed counts as a baseline, not as 800 new items."""
    path = os.path.join(DATA_DIR, "strains.json")
    empty = {"first": {}, "deals": [], "ids": set(), "baseline": False, "date": None}
    if not os.path.exists(path):
        return empty
    try:
        payload = json.load(open(path))
    except (json.JSONDecodeError, OSError):
        return empty
    recs = payload.get("strains") or []
    meta = payload.get("meta") or {}
    first = {r.get("id"): r.get("first_seen") for r in recs if r.get("id") and r.get("first_seen")}
    ids = {r.get("id") for r in recs if r.get("id")}
    stamp = (meta.get("snapshot_utc") or "")[:10] or None
    return {
        "first": first,
        "deals": meta.get("deals") or [],
        "ids": ids,
        "baseline": bool(ids) and not first,
        "date": stamp,
    }


def build_changes(previous, records, deals, now):
    """Daily diff: new and gone products, new and gone specials."""
    known = previous["ids"]
    baseline = previous["baseline"] or not known
    added = [] if baseline else [
        {"id": r["id"], "name": r["strain"], "brand": r.get("brand"),
         "product_class": r.get("product_class"), "first_seen": r.get("first_seen")}
        for r in records if r["id"] not in known
    ]
    removed = [{"id": pid} for pid in sorted(known - {r["id"] for r in records})]
    prev_labels = {d.get("label") for d in previous["deals"]}
    now_labels = {d.get("label") for d in deals}
    return {
        "generated_utc": now.isoformat(timespec="seconds"),
        "baseline": baseline,
        "added": added,
        "removed": removed,
        "deals_added": sorted(l for l in now_labels - prev_labels if l),
        "deals_removed": sorted(l for l in prev_labels - now_labels if l),
    }


# ------------------------------------------------------------------------ main
def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(PHOTO_DIR, exist_ok=True)
    session = make_session()

    print(f"1/6  category HTML  {CATEGORY_URL}")
    status, html = fetch_html(CATEGORY_URL, session)
    print(f"     HTTP {status}, {len(html)} bytes")
    next_data, dispensary, taxes, sections = store_context(html)
    if not dispensary:
        sys.exit("Could not read dispenser data from the page HTML.")

    sub_links = set(find_subcategory_links(html))
    for candidate in SUBCATEGORY_GUESSES:
        sub_links.add(candidate)
    reachable = []
    for sub in sorted(sub_links):
        try:
            code, _ = fetch_html(f"{CATEGORY_URL}/{sub}", session)
            if code == 200:
                reachable.append(sub)
        except Exception:
            pass
    print(f"2/6  subcategory pages reachable: {reachable or 'none'}")

    ctx = {"staff_picks": set(), "new_drops": set()}
    previous = load_previous()
    ctx["first_seen"] = previous["first"]
    ctx["prev_ids"] = previous["ids"]
    ctx["baseline"] = previous["baseline"] or not previous["ids"]
    ctx["baseline_date"] = previous["date"]
    ctx["now"] = datetime.now(timezone.utc)

    # Whole recreational menu, all product types, in one pass.
    base_filter = {
        "dispensaryId": dispensary["id"],
        "Status": "Active",
        "pricingType": "rec",
    }

    print("3/6  GraphQL menu pages")
    products = []
    page = 0
    total_pages = 1
    total_count = 0
    try:
        while page < total_pages:
            result = gql(
                session,
                {"productsFilter": base_filter, "page": page, "perPage": 50},
            )
            info = result.get("queryInfo") or {}
            total_pages = info.get("totalPages") or 1
            total_count = info.get("totalCount") or 0
            batch = result.get("products") or []
            products.extend(batch)
            print(f"     page {page + 1}/{total_pages}  +{len(batch)}  total {len(products)}/{total_count}")
            page += 1
            time.sleep(0.4)
        for staff in gql(session, {"productsFilter": {**base_filter, "staffPicks": True}, "page": 0, "perPage": 50}).get("products", []):
            ctx["staff_picks"].add(staff.get("_id"))
        for sub in reachable:
            extra = gql(
                session,
                {"productsFilter": {**base_filter, "subcategories": [sub]}, "page": 0, "perPage": 50},
                tries=1,
            )
            for prod in extra.get("products") or []:
                if prod.get("_id") not in {p.get("_id") for p in products}:
                    products.append(prod)
    except Exception as exc:
        print(f"     API path failed: {exc}")
        print("     falling back to the HTML scrape")
        products = html_fallback_products(html)
        if not products:
            sys.exit("No products found from the API or the HTML.")

    # "New Drop" comes from the store's New Drops collection section.
    new_drop_section = next(
        (s for s in sections if s.get("collectionId") and "new" in (s.get("label") or "").lower()),
        None,
    )
    if new_drop_section:
        try:
            extra = gql(
                session,
                {
                    "productsFilter": {
                        **base_filter,
                        "collectionId": new_drop_section["collectionId"],
                    },
                    "page": 0,
                    "perPage": 50,
                },
                tries=1,
            )
            for prod in extra.get("products") or []:
                ctx["new_drops"].add(prod.get("_id"))
        except Exception:
            pass

    # Gear and clothing carry no cannabis data; leave them out.
    dropped = [p for p in products if (p.get("type") or "") in SKIP_TYPES]
    products = [p for p in products if (p.get("type") or "") not in SKIP_TYPES]
    print(f"     {len(products)} cannabis products, {len(dropped)} gear/clothing items skipped")

    print("3b/6 hydrating product images")
    hydrate_images(session, products, dispensary["id"])

    print("4/6  normalizing")
    records = [normalize(p, ctx) for p in products]
    records = [r for r in records if r.get("id")]
    # dedupe by id, keep the newest scrape result
    seen = {}
    for rec in records:
        seen[rec["id"]] = rec
    records = list(seen.values())
    records.sort(key=lambda r: (r["price_per_gram"] or 1e9))

    print("4b/6 weekly deals")
    deals, deal_links = [], []
    try:
        specials_status, specials_html = fetch_html(SPECIALS_URL, session)
        if specials_status == 200:
            deals, deal_links = parse_deals(session, specials_html, products, dispensary["id"])
    except Exception as exc:
        print(f"     specials page failed: {exc}")
    now_iso = datetime.now(timezone.utc).isoformat()
    live = []
    for deal in deals:
        if "med only" in deal["label"].lower():
            continue
        if deal.get("end") and deal["end"] < now_iso:
            continue
        ids = match_deal_products(deal, records)
        deal["product_ids"] = sorted(ids)
        deal["count"] = len(ids)
        if ids:
            live.append(deal)
    deals = live
    print(f"     {len(deals)} live deals, {len(deal_links)} deal pages")

    print("5/6  photo audit")
    flag_generic_photos(session, records)
    counts = {}
    for rec in records:
        counts[rec["photo_kind"]] = counts.get(rec["photo_kind"], 0) + 1
    print(f"     {counts}")

    flower_records = [r for r in records if r["product_class"] == "Flower"]
    prefer_bud_photos(flower_records)
    borrow_sibling_photos(flower_records)
    resolved = attach_reference_photos(
        session, flower_records, os.path.join(DATA_DIR, "photo-cache.json")
    )
    # Non-flower classes never get a borrowed strain photo; a missing store
    # image stays an honest placeholder.
    for rec in records:
        if rec["product_class"] != "Flower" and rec.get("photo_kind") in ("generic", "reference"):
            rec["photo_kind"] = "store" if rec.get("image_local") else "none"
            if rec["photo_kind"] == "none":
                rec["image_local"] = None

    now = datetime.now(timezone.utc)
    et = now.astimezone(timezone(timedelta(hours=-5)))
    for rec in records:
        for key in ("_img_hash", "_img_size", "_tiny", "_data"):
            rec.pop(key, None)
        rec.setdefault("image_local", None)
        rec.setdefault("store_image_url", None)
        rec.setdefault("photo_caption", None)
        rec["snapshot_utc"] = now.isoformat(timespec="seconds")

    counts_by_class = {}
    for rec in records:
        counts_by_class[rec["product_class"]] = counts_by_class.get(rec["product_class"], 0) + 1
    changes = build_changes(previous, records, deals, now)

    tax_sales = next((t["rate"] for t in taxes if (t.get("name") or "").lower().startswith("sales")), 0.08)
    tax_excise = next((t["rate"] for t in taxes if "excise" in (t.get("name") or "").lower()), 0.10)

    meta = {
        "store": {
            "name": dispensary.get("name"),
            "address": dispensary.get("address"),
            "cName": dispensary.get("cName"),
            "phone": dispensary.get("phone"),
            "timezone": dispensary.get("timezone"),
            "menu_source": CATEGORY_URL,
        },
        "snapshot_utc": now.isoformat(timespec="seconds"),
        "snapshot_et": et.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "snapshot_label": et.strftime("%-d %b %Y, %-I:%M %p ET"),
        "product_count": len(records),
        "flower_count": counts_by_class.get("Flower", 0),
        "counts_by_class": counts_by_class,
        "new_product_count": len(changes["added"]),
        "new_deal_count": len(changes["deals_added"]),
        "in_stock_count": sum(1 for r in records if r["in_stock"]),
        "on_sale_count": sum(1 for r in records if r["original_price"]),
        "reference_photo_count": sum(1 for r in records if r["photo_kind"] == "reference"),
        "no_photo_count": sum(1 for r in records if r["photo_kind"] == "none"),
        "store_photo_count": sum(1 for r in records if r["photo_kind"] == "store"),
        "taxes": {
            "sales_rate": tax_sales,
            "excise_rate": tax_excise,
            "note": "Ohio adds 10% adult-use excise plus 8% local sales tax at checkout. Shelf prices shown.",
        },
        "subcategory_pages": reachable,
        "deals": deals,
        "deal_links": deal_links,
        "specials_url": SPECIALS_URL,
        "source": "Dutchie GraphQL (api.dutchie.com) \u2014 same query the storefront uses; HTML scrape is the fallback.",
    }

    json.dump(
        {"meta": meta, "strains": records},
        open(os.path.join(DATA_DIR, "strains.json"), "w"),
        indent=1,
        ensure_ascii=False,
    )
    json.dump(meta, open(os.path.join(DATA_DIR, "meta.json"), "w"), indent=1)
    json.dump(changes, open(os.path.join(DATA_DIR, "changes.json"), "w"), indent=1, ensure_ascii=False)

    csv_fields = [
        "id", "strain", "name_on_menu", "brand", "product_line", "strain_type",
        "thc_percent", "cbd_percent", "terpenes_percent", "weight_g", "option",
        "price", "original_price", "discount_pct", "price_per_gram",
        "in_stock", "quantity", "badges", "deal_text", "image_url", "image_local",
        "photo_kind", "photo_source_url", "photo_credit", "photo_license",
        "photo_caption", "store_image_url", "product_url", "category", "subcategory",
        "medical_only", "rec_only", "snapshot_utc",
        "product_class", "thc_mg", "cbd_mg", "first_seen", "is_new", "effect_note",
    ]
    with open(os.path.join(DATA_DIR, "strains.csv"), "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields, extrasaction="ignore")
        writer.writeheader()
        for rec in records:
            row = dict(rec)
            row["badges"] = " | ".join(rec.get("badges") or [])
            row["options"] = ""
            writer.writerow(row)

    print("6/6  done")
    print(f"     products: {len(records)}  in stock: {meta['in_stock_count']}  on sale: {meta['on_sale_count']}")
    print(f"     by class: {counts_by_class}")
    print(f"     new since last run: {len(changes['added'])} products, {len(changes['deals_added'])} deals")
    print(f"     photos: store {meta['store_photo_count']}, reference {meta['reference_photo_count']}, none {meta['no_photo_count']}")
    print(f"     snapshot: {meta['snapshot_label']}")


if __name__ == "__main__":
    main()
