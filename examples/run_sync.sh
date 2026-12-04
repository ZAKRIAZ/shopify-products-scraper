#!/usr/bin/env bash
# Run the Shopify Scraper Actor and get its rows back in one HTTP request (Apify's run-sync endpoint).
# Uses YOUR Apify API token from APIFY_TOKEN; Apify bills your account per result.
# The endpoint waits at most 300 seconds (HTTP 408 after that, while the run keeps going on Apify),
# so for a big catalog start the run and poll it instead (python -m shopify_products_scraper does that).
# Change format=json to format=csv for a CSV file.
set -euo pipefail

curl -sS -X POST \
  "https://api.apify.com/v2/acts/flash_scraper~shopify-store-scraper/run-sync-get-dataset-items?format=json" \
  -H "Authorization: Bearer ${APIFY_TOKEN:?set APIFY_TOKEN to your Apify API token}" \
  -H "Content-Type: application/json" \
  -d '{"storeUrls": ["allbirds.com"], "maxProducts": 5}'
