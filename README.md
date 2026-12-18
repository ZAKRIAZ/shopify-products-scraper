# Shopify Products Scraper: export a store's public products JSON to CSV or JSON

A **Shopify product scraper** and **Shopify store scraper** for Python and the command line: give it a store URL and get that store's public **Shopify products JSON** feed (`/products.json`) back as flat rows (title, vendor, product type, tags, price range, variant count, in-stock flag, images, timestamps) plus one store profile row, as JSON, JSON Lines or CSV.

> **What this repository is.** It does not scrape Shopify on your machine. It is a small client for the [Shopify Scraper](https://apify.com/flash_scraper/shopify-store-scraper) Actor (`flash_scraper/shopify-store-scraper`) on Apify, maintained by the Actor's publisher. The Actor runs in Apify's cloud under **your own Apify account and API token** (`APIFY_TOKEN`), and **Apify bills your account**: from $3.00 per 1,000 product results on the Free plan ([live pricing](https://apify.com/flash_scraper/shopify-store-scraper/pricing)).

![Real run: a Shopify store's products with prices and variants](assets/demo.gif)

## Quick start (Python + apify-client)

1. Sign up at [apify.com](https://apify.com) and create a token ([Settings > API & Integrations](https://console.apify.com/settings/integrations) > Create a new token; Apify shows its value only once).
2. `pip install apify-client` (version 3 needs Python 3.11+) and `export APIFY_TOKEN=<your token>`.
3. Run this ([examples/quickstart_apify_client.py](examples/quickstart_apify_client.py)):

```python
import os
from apify_client import ApifyClient  # pip install apify-client

client = ApifyClient(os.environ["APIFY_TOKEN"])  # your own Apify API token
run = client.actor("flash_scraper/shopify-store-scraper").call(
    run_input={"storeUrls": ["allbirds.com"], "maxProducts": 5}
)
for row in client.dataset(run.default_dataset_id).iterate_items():
    if row.get("record_type") != "store":  # skip the one store profile row
        print(row["title"], row["price_min"], row["in_stock"])
```

It prints each product's title, lowest price and in-stock flag. This input delivers up to 6 rows (5 products and 1 store row), so it costs at most $0.018 plus a $0.00005 start fee on the Free plan.

In apify-client 3.x, `call()` returns a `Run` object. On Python 3.9 or 3.10, pip installs an older apify-client whose `call()` returns a dict, so `run.default_dataset_id` raises AttributeError there: use `run["defaultDatasetId"]` instead, or this repository's [command line](#command-line-this-repository), which needs no dependencies.

## Quick start (curl, one request)

```bash
curl -X POST "https://api.apify.com/v2/acts/flash_scraper~shopify-store-scraper/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"storeUrls": ["allbirds.com"], "maxProducts": 5}'
```

The response is the JSON array of rows; add `?format=csv` to the URL for CSV. This run-sync endpoint waits at most 300 seconds. After that it answers HTTP 408 while the run keeps going (and billing) on Apify, so for a whole catalog start the run with `POST .../runs` and read its dataset when it finishes. That is what this repository's CLI does. Script: [examples/run_sync.sh](examples/run_sync.sh).

## Command line (this repository)

No dependencies, Python 3.9+. Clone this repository, then from its folder:

```bash
pip install .                      # optional: `python -m` also works straight from the clone
export APIFY_TOKEN=<your token>
python -m shopify_products_scraper allbirds.com --max-products 5 -o allbirds.json
```

Progress goes to stderr, rows to the file (or stdout):

```text
Started run <run id>: https://console.apify.com/view/runs/<run id>
  SUCCEEDED: Done - 6 row(s) delivered across 1 store URL(s), priced in the US market. ...
Wrote 6 rows to allbirds.json
```

More examples:

```bash
# one row per variant (variant_id, sku, price, compare_at_price, available) as CSV
python -m shopify_products_scraper allbirds.com --max-products 20 --variants --format csv -o variants.csv

# a whole catalog (up to the 25,000 products Shopify's feed serves) with plain-text descriptions
python -m shopify_products_scraper www.example-store.com --max-products 0 --description text -o catalog.json

# one collection only
python -m shopify_products_scraper https://www.example-store.com/collections/sale --max-products 0

# price & stock monitor: schedule it; after the first (baseline) run only changes come back
python -m shopify_products_scraper www.example-store.com --max-products 0 --only-changed --format jsonl

# find Shopify stores by niche: one row per store (with its public email when the store shows one)
python -m shopify_products_scraper --niche coffee --max-stores 20 --format csv -o coffee-stores.csv

# print the Actor input without calling Apify (free)
python -m shopify_products_scraper allbirds.com --variants --currency --dry-run

# cap what a run may charge your account
python -m shopify_products_scraper allbirds.com --max-products 0 --max-charge-usd 1.50 -o allbirds.json
```

Exit codes: `0` the run SUCCEEDED, `1` the run did not succeed or the API refused (rows it delivered are still written), `2` bad arguments or no `APIFY_TOKEN`, `130` interrupted (the run keeps going on Apify; the message links it so you can abort it).

<details>
<summary><code>python -m shopify_products_scraper --help</code></summary>

```text
usage: python -m shopify_products_scraper [-h] [--max-products N] [--variants]
                                          [--description {none,text,html,both}]
                                          [--currency] [--no-store-profile]
                                          [--collections] [--only-changed]
                                          [--webhook-url URL]
                                          [--niche KEYWORD] [--max-stores N]
                                          [--store-country CC]
                                          [--min-products N] [--require-email]
                                          [--no-contacts] [--market CC]
                                          [--input-json JSON]
                                          [--max-charge-usd USD] [--memory MB]
                                          [--timeout SECS] [--sync]
                                          [--actor ID] [--dry-run]
                                          [--format {json,jsonl,csv}]
                                          [-o FILE] [--version]
                                          [STORE_URL ...]
```

Run it for the full option list with descriptions and examples.

</details>

## Python client (this repository)

```python
from shopify_products_scraper import ShopifyProductsScraper

scraper = ShopifyProductsScraper()  # reads APIFY_TOKEN; never logs or prints it
result = scraper.scrape(["allbirds.com"], max_products=5, max_total_charge_usd=0.10)

print(result.status, result.status_message)  # SUCCEEDED, the Actor's own summary
for product in result.products:              # product rows (result.stores holds the store rows)
    print(product["title"], product["price_min"], product["in_stock"])
```

- Keyword arguments are the Actor's input fields in snake_case: `max_products`, `one_row_per_variant`, `description_format`, `include_currency`, `include_store_profile`, `include_collections`, `only_changed_products`, `webhook_url`, `market`, `niche_keywords`, `max_stores`, `store_country`, `min_products`, `require_email`, `include_contacts`, `proxy_configuration`, plus `extra={...}` for anything else. Only what you pass is sent; the rest keeps the Actor's defaults.
- Run options: `max_total_charge_usd`, `memory_mbytes`, `timeout_secs`, `build`, `max_wait_secs`, `on_status` (a callback that gets each polled run object).
- `scrape(..., sync=True)` uses the run-sync endpoint (one request, 300-second limit, rows only).
- Lower level: `start()`, `wait()`, `get_items()` / `iter_items()` (paged), `abort()`, `call(run_input)` for a raw input dict.
- Errors: `MissingTokenError`, `ApifyApiError` (`.status`, `.error_type`, `.message`), `SyncTimeoutError` (HTTP 408), `RunWaitTimeout`. GET requests are retried on 429 / 5xx and network errors; starting a run is retried only on 429, so a network blip cannot start (and bill) a second run.
- `ShopifyProductsScraper(actor_id="you/your-copy")` points the client at another Actor with the same input, such as your own copy.

## Inputs

Field names are the Actor's input fields (send them as JSON with `apify-client` or curl). Defaults are the Actor's own.

**Catalog mode** (store URLs):

| Input field | CLI flag | Default | What it does |
|---|---|---|---|
| `storeUrls` | `STORE_URL ...` | `["https://www.kith.com"]` when omitted (this client always sends yours) | Shopify store URLs or bare domains. A collection URL (`/collections/sale`) exports only that collection; a product URL exports its store's catalog; a store listed twice is read and billed once. |
| `maxProducts` | `--max-products N` | `50` | Products per store. `0` = the whole catalog, up to the 25,000 products Shopify's public feed serves per store. A large store takes about 100 requests and can trigger HTTP 429 throttling, so start with a limit. |
| `oneRowPerVariant` | `--variants` | `false` | One row per variant (`variant_id`, `variant_title`, `sku`, `price`, `compare_at_price`, `available`, `grams`) instead of one row per product with a price range. |
| `descriptionFormat` | `--description` | `"none"` | `text` adds a plain-text `description` column, `html` the store's own `body_html`, `both` both. Read from the same feed: no extra request and no extra row. |
| `includeCurrency` | `--currency` | `false` | Adds a `currency` column (ISO code such as `GBP`) to every row: the currency the store answered in for the chosen market. |
| `includeStoreProfile` | `--no-store-profile` turns it off | `true` | One extra `record_type: "store"` row per store whose `/meta.json` answers: location, currency, catalogue size, collection count, shipping reach, card brands, theme, social handles. It is billed like any row. |
| `includeCollections` | `--collections` | `false` | Adds the store's published collections (title, handle, product count, URL; up to 250) to the store row. |
| `onlyChangedProducts` | `--only-changed` | `false` | Price & stock monitor. The first run of a store is its baseline (the normal catalog, billed as usual); later runs deliver only new products and price, compare-at price or availability changes, plus, with `maxProducts` `0`, products no longer in the store's public catalog, each tagged in `change_types`. Unchanged products are not delivered or billed. The memory is kept per store and market in your Apify account. |
| `webhookUrl` | `--webhook-url URL` | none | After a run that delivers rows, POSTs a digest to a Slack or Discord webhook, or JSON with the first 20 rows to any other URL (n8n, Make, Zapier). Quiet runs send nothing; a failed alert never fails the run. |

**Find-stores mode** (instead of store URLs; `storeUrls` is then ignored):

| Input field | CLI flag | Default | What it does |
|---|---|---|---|
| `nicheKeywords` | `--niche KEYWORD` | none | Finds popular Shopify stores whose web address contains the word (up to 20 keywords), from the Chrome UX Report list of the 1 million most-visited sites. Each store is confirmed on its own `/meta.json`; only confirmed stores are delivered and billed. |
| `maxStores` | `--max-stores N` | `50` | Stop after this many confirmed stores (1-500). |
| `includeContacts` | `--no-contacts` turns it off | `true` | Public email addresses found on each store's homepage and `/pages/contact`. |
| `storeCountry` | `--store-country CC` | `[]` | Keep only stores whose `/meta.json` country is one of these ISO-2 codes. |
| `minProducts` | `--min-products N` | `0` | Keep only stores with at least this many published products. |
| `requireEmail` | `--require-email` | `false` | Keep only stores where a public email was found (needs contacts on). |

**Both modes:**

| Input field | CLI flag | Default | What it does |
|---|---|---|---|
| `market` | `--market CC` | `"US"` | Two-letter market to price in (`US`, `GB`, `DE`...). Shopify localises prices to the requesting IP, so this pins it. A store that does not sell in that market answers in its own currency. |
| `proxyConfiguration` | `--input-json` | Apify Proxy (datacenter) | Shopify blocks Apify's bare run IP, so leave the default on. |

**Run options** (query parameters of the run request): `maxTotalChargeUsd` (`--max-charge-usd`) caps what the run may charge, `memory` (`--memory`, default 512 MB) and `timeout` (`--timeout`, default 3,600 s).

## Example output

Real rows captured on 2026-12-04 with `python -m shopify_products_scraper allbirds.com --max-products 5` (default product mode, US market, prices in USD). All 6 rows: [examples/allbirds_products.json](examples/allbirds_products.json).

| title | product_type | price_min | price_max | in_stock | variants_count |
|---|---|---|---|---|---|
| Women's Recycled Tee - Logo - Heathered Grey | Apparel | 25 | 25 | true | 5 |
| Women's Recycled Tee - Logo - Natural White | Apparel | 25 | 25 | true | 5 |
| Women's Wool Runner Mizzles - Natural Black (Natural Black Sole) | Shoes | 125 | 125 | true | 7 |
| Women's Tree Breezer - Warm Camel (Dark Anthracite Sole) | Shoes | 105 | 105 | true | 13 |
| Women's Tree Glider - Warm White/Multi (Natural White Sole) | Shoes | 140 | 140 | true | 13 |

One product row, exactly as delivered:

```json
{
  "store": "https://allbirds.com",
  "product_id": 6864321642576,
  "title": "Women's Recycled Tee - Logo - Heathered Grey",
  "handle": "womens-recycled-tee-logo",
  "url": "https://allbirds.com/products/womens-recycled-tee-logo",
  "vendor": "Allbirds",
  "product_type": "Apparel",
  "tags": [
    "allbirds::carbon-score => 5.9",
    "allbirds::cfId => color-womens-allgd-ctn-script-tee-heathered-grey",
    "allbirds::complete => true",
    "allbirds::edition => classic",
    "allbirds::gender => womens",
    "allbirds::hue => grey",
    "allbirds::hue => multi color",
    "allbirds::master => womens-recycled-tee-logo",
    "allbirds::material => cotton",
    "allbirds::price-tier => tier-4",
    "allbirds::silhouette => tee",
    "bfcm-womens",
    "FRESH_CUTS",
    "OOS DNS",
    "shoprunner",
    "tier-3",
    "WRENTHAM OUTLETS",
    "YCRF_womens-move-apparel",
    "YGroup_ygroup_womens-recycled-tee-logo"
  ],
  "image": "https://cdn.shopify.com/s/files/1/1104/4168/products/A10700W001-Graphic_SS-Logo-Tee-Front-Global-Womens-Heathered_Grey.png?v=1698185497",
  "images_count": 1,
  "created_at": "2023-08-09T03:02:52-07:00",
  "published_at": "2026-11-27T16:08:50-08:00",
  "updated_at": "2026-12-04T08:24:17-08:00",
  "variants_count": 5,
  "price_min": 25,
  "price_max": 25,
  "in_stock": true
}
```

The store profile row from the same run (`record_type: "store"`):

```json
{
  "record_type": "store",
  "store": "https://allbirds.com",
  "store_id": 11044168,
  "store_name": "Allbirds",
  "store_domain": "www.allbirds.com",
  "myshopify_domain": "weareallbirds.myshopify.com",
  "store_city": "Beverly Hills",
  "store_province": "California",
  "store_country": "US",
  "store_currency": "USD",
  "money_format": "${{amount}}",
  "store_description": "The world’s most comfortable shoes, made with natural materials like merino wool, eucalyptus tree fiber, and sugar cane, Allbirds has created the comfiest shoes on the planet.",
  "published_products_count": 319,
  "published_collections_count": 1354,
  "ships_to_country_count": 30,
  "ships_worldwide": false,
  "accepted_card_brands": ["visa", "master", "american_express", "discover", "diners_club"],
  "offers_shop_pay_installments": true,
  "theme_name": "[DNAM Theme July 2026]",
  "theme_id": "130450260048",
  "instagram": "allbirds",
  "facebook": "weareallbirds",
  "tiktok": "weareallbirds",
  "twitter": "allbirds",
  "youtube": null
}
```

Columns at a glance:

- **Every product or variant row:** `store`, `product_id`, `title`, `handle`, `url`, `vendor`, `product_type`, `tags`, `image` (first image, `null` if none), `images_count`, `created_at`, `published_at`, `updated_at`.
- **One row per product** (default): `variants_count`, `price_min`, `price_max`, `in_stock`.
- **One row per variant** (`--variants`): `variant_id`, `variant_title`, `sku`, `price`, `compare_at_price` (`null` unless marked down), `available`, `grams`.
- **Optional:** `description` / `body_html` (`--description`), `currency` (`--currency`), `collection` (rows of a collection URL), `change_types`, `previous_price`, `previous_compare_at_price`, `previous_available`, `changes`, `removed_detected_at` (`--only-changed`).
- **CSV from this CLI:** one column per field (the union over all rows); lists such as `tags` are written as JSON inside their cell.

## Pricing

The Actor is paid per event, and Apify bills **your** Apify account, the one that owns `APIFY_TOKEN`. Live prices read 2026-12-18 from the public Apify Store API, as on the Actor's [pricing tab](https://apify.com/flash_scraper/shopify-store-scraper/pricing):

| Event | Free | Starter | Scale | Business |
|---|---|---|---|---|
| Product result (each dataset row) | $3.00 / 1,000 | $3.00 / 1,000 | $3.00 / 1,000 | $3.00 / 1,000 |
| Actor start (per run, at the default 512 MB memory) | $0.00005 | $0.00005 | $0.00004 | $0.00003 |
| Platform usage | included | included | included | included |

- So it is **from $3.00 per 1,000 product results on the Free plan**, plus the start fee. The pricing tab shows the Free plan at $0/month with $5 to spend in Apify Store, which it equates to up to 1,666 product results.
- Every dataset row counts as a result: product rows, variant rows (one per variant with `--variants`), the store profile row, monitor change rows and find-stores rows. Variant mode makes more rows than product mode for the same store.
- A URL that is not a live Shopify store, and a run that delivers nothing, cost only the start fee. Description and currency columns add no rows.
- Cap a run with `--max-charge-usd` (the API's `maxTotalChargeUsd`). Prices can change; the pricing tab is the source of truth.

## Limits

- **No stock quantities.** Shopify's public feed carries no inventory counts, so `in_stock` / `available` are true or false only.
- **No sales, revenue or best-seller rankings, no reviews, and no Shopify App Store data.**
- **No password-protected storefronts.** They are skipped with a warning, never logged into. A store that disabled its public product feed is skipped too; its store row still comes back when its `/meta.json` answers.
- **25,000 products per store at most.** Shopify's public feed stops at 100 pages of 250. A bigger catalog delivers its first 25,000 products and the run marks it as capped.
- **Throttling.** A store that answers HTTP 429, 403 or 430 is retried on up to 5 proxy IPs, resuming at the page it stopped on, then skipped and named in the run's status message. Rows read before it stopped stay delivered and billed.
- **Prices are localised by Shopify.** The Actor pins one market (`US` by default). A store that does not sell in that market answers in its own currency, so add `--currency` when you compare stores.
- **Theme and social handles are best-effort.** They are read from the storefront HTML; `theme_name` is the merchant's own label for the installed theme, often not the theme's public name.
- **Find-stores mode** only finds stores whose web address contains your word, among the 1 million most-visited sites. About 7% of Shopify stores sit behind their own CDN and are missed. It returns no phone numbers.
- **This repository needs an Apify account and network access to `api.apify.com`;** it scrapes nothing locally. `--sync` gives up after 300 seconds while the run keeps going; the default mode waits for runs of any length.

## FAQ

**Is there an API for Shopify products JSON?**
Yes. Shopify storefronts serve their catalog publicly at `https://<store>/products.json`, 250 products per page and at most 25,000 per store, unless the merchant disabled it. The Shopify Scraper Actor pages through that feed for you, and this client returns the rows as JSON, JSON Lines or CSV.

**Do I need a Shopify API key or access to the store's admin?**
No. The Actor reads public storefront endpoints (`/products.json`, `/meta.json`), so it works on other merchants' stores, not just your own. You need an Apify account and API token instead: the run happens on Apify, and Apify bills your account.

**How much does it cost to scrape a Shopify store?**
From $3.00 per 1,000 product results on the Free plan, plus a start fee of $0.00005 per run. A 500-product catalog in product mode is 501 rows with the store row: about $1.50. See the [pricing tab](https://apify.com/flash_scraper/shopify-store-scraper/pricing) for current prices.

**Can it return inventory quantities or sales numbers?**
No. Shopify's public feed has availability flags (`in_stock`, `available`) but no stock counts, and Shopify does not publish sales numbers.

**How do I export a Shopify store's products to CSV?**
Run `python -m shopify_products_scraper <store> --max-products 0 --format csv -o products.csv`, or add `?format=csv` to the run-sync URL. With `--variants` you get one row per SKU.

**How do I track a competitor's Shopify prices?**
Run `--only-changed` with `--max-products 0` on a schedule (cron, or an Apify Schedule with `"onlyChangedProducts": true`). The first run of each store is a baseline; later runs return only new products and price, compare-at price or stock changes, each tagged in `change_types`, priced in one pinned market. Unchanged products are not delivered or billed.

## Use it from AI agents (MCP)

The same Actor is available through Apify's MCP server: add `https://mcp.apify.com` as a custom connector (OAuth, or `Authorization: Bearer <APIFY_TOKEN>`) and call `flash_scraper/shopify-store-scraper`, or load it as its own tool with `https://mcp.apify.com?tools=flash_scraper/shopify-store-scraper`. Runs started that way are billed to your Apify account in the same way.

## Repository layout

| Path | What it is |
|---|---|
| `shopify_products_scraper/client.py` | The client: builds the input, starts the run, waits, reads the dataset (standard library only) |
| `shopify_products_scraper/cli.py` | The command line (`python -m shopify_products_scraper`) |
| `examples/allbirds_products.json` | Real output of the example run above |
| `examples/quickstart_apify_client.py` | The 10-line `apify-client` quick start |
| `examples/run_sync.sh` | The curl quick start |
| `tests/` | Unit tests; HTTP is mocked, nothing touches the network |

Run the tests with `python -m unittest` (or `pip install pytest` and `python -m pytest`).

## Guides

- [Best Shopify Scrapers on Apify in 2026, Compared](https://zakriaz.github.io/flash-scrape-blog/best-shopify-scrapers-apify-2026/): a dated comparison of Shopify scrapers on the Apify Store.

## License

MIT, see [LICENSE](LICENSE). The client is MIT-licensed; running the Actor is a paid Apify service billed to your Apify account. Use scraped data responsibly and within applicable laws and each store's terms.
