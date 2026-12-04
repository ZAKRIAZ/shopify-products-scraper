import os
from apify_client import ApifyClient  # pip install apify-client

client = ApifyClient(os.environ["APIFY_TOKEN"])  # your own Apify API token
run = client.actor("flash_scraper/shopify-store-scraper").call(
    run_input={"storeUrls": ["allbirds.com"], "maxProducts": 5}
)
for row in client.dataset(run.default_dataset_id).iterate_items():
    if row.get("record_type") != "store":  # skip the one store profile row
        print(row["title"], row["price_min"], row["in_stock"])
