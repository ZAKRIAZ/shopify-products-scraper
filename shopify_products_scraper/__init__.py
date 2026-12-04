"""Shopify products scraper: a small Python client and CLI for the Shopify Scraper Actor on Apify.

It runs ``flash_scraper/shopify-store-scraper`` on Apify with your own API token
(``APIFY_TOKEN``) and returns the rows: products, variants, prices, SKUs, in-stock
flags and store profiles read from each store's public ``/products.json`` feed.
Apify bills your Apify account for each run.
"""

from ._version import __version__
from .client import (
    ACTOR_ID,
    ACTOR_URL,
    ApifyApiError,
    ApifyError,
    MissingTokenError,
    RunResult,
    RunWaitTimeout,
    ShopifyProductsScraper,
    SyncTimeoutError,
    build_input,
    normalize_actor_id,
)

__all__ = [
    "ACTOR_ID",
    "ACTOR_URL",
    "ApifyApiError",
    "ApifyError",
    "MissingTokenError",
    "RunResult",
    "RunWaitTimeout",
    "ShopifyProductsScraper",
    "SyncTimeoutError",
    "__version__",
    "build_input",
    "normalize_actor_id",
]
