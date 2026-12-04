import os
import unittest
import urllib.error
from unittest import mock

from shopify_products_scraper import (
    ACTOR_ID,
    ApifyApiError,
    ApifyError,
    MissingTokenError,
    RunWaitTimeout,
    ShopifyProductsScraper,
    SyncTimeoutError,
    build_input,
    normalize_actor_id,
)

from .fake_http import FakeHTTP, run_object

TOKEN = "test-token-not-real"
BASE = "https://api.apify.com/v2"
PRODUCT = {"store": "https://www.example-store.com", "title": "Wool Runner", "price_min": 98.0, "in_stock": True}
STORE = {"store": "https://www.example-store.com", "record_type": "store", "store_currency": "USD"}


def make_client(**kwargs):
    client = ShopifyProductsScraper(TOKEN, **kwargs)
    client.sleeps = []
    client._sleep = client.sleeps.append  # never really sleep in tests
    return client


class BuildInputTests(unittest.TestCase):
    def test_only_given_fields_are_sent(self):
        self.assertEqual(build_input(["allbirds.com"]), {"storeUrls": ["allbirds.com"]})

    def test_maps_python_names_to_actor_input_names(self):
        run_input = build_input(
            ["allbirds.com", " https://www.example-store.com/collections/sale "],
            max_products=0,
            one_row_per_variant=True,
            description_format="text",
            only_changed_products=True,
            webhook_url="https://hooks.example.com/x",
            include_store_profile=False,
            include_collections=True,
            market="GB",
            include_currency=True,
        )
        self.assertEqual(
            run_input,
            {
                "storeUrls": ["allbirds.com", "https://www.example-store.com/collections/sale"],
                "maxProducts": 0,
                "descriptionFormat": "text",
                "webhookUrl": "https://hooks.example.com/x",
                "market": "GB",
                "oneRowPerVariant": True,
                "onlyChangedProducts": True,
                "includeStoreProfile": False,
                "includeCollections": True,
                "includeCurrency": True,
            },
        )

    def test_a_single_string_is_one_store(self):
        self.assertEqual(build_input("allbirds.com")["storeUrls"], ["allbirds.com"])

    def test_find_stores_mode(self):
        run_input = build_input(
            niche_keywords=["coffee", "candle"],
            max_stores=20,
            store_country="US",
            min_products=10,
            require_email=True,
            include_contacts=True,
        )
        self.assertEqual(
            run_input,
            {
                "nicheKeywords": ["coffee", "candle"],
                "maxStores": 20,
                "storeCountry": ["US"],
                "minProducts": 10,
                "includeContacts": True,
                "requireEmail": True,
            },
        )
        self.assertNotIn("storeUrls", run_input)

    def test_needs_a_store_or_a_keyword(self):
        with self.assertRaises(ValueError):
            build_input()
        with self.assertRaises(ValueError):
            build_input(["  ", ""])

    def test_rejects_both_modes_at_once(self):
        with self.assertRaises(ValueError):
            build_input(["allbirds.com"], niche_keywords=["coffee"])

    def test_validates_numbers_and_choices(self):
        bad = [
            {"max_products": -1},
            {"max_products": True},
            {"max_products": 2.5},
            {"description_format": "markdown"},
            {"max_stores": 0},
            {"max_stores": 501},
            {"min_products": -5},
        ]
        for kwargs in bad:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                build_input(["allbirds.com"], **kwargs)

    def test_extra_is_merged_last(self):
        run_input = build_input(["a.com"], max_products=5, extra={"maxProducts": 7, "proxyConfiguration": {}})
        self.assertEqual(run_input["maxProducts"], 7)
        self.assertEqual(run_input["proxyConfiguration"], {})


class ActorIdTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(normalize_actor_id("flash_scraper/shopify-store-scraper"), ACTOR_ID)
        self.assertEqual(normalize_actor_id("flash_scraper~shopify-store-scraper"), ACTOR_ID)
        self.assertEqual(normalize_actor_id("https://apify.com/flash_scraper/shopify-store-scraper"), ACTOR_ID)
        self.assertEqual(normalize_actor_id("AbC123xyz"), "AbC123xyz")

    def test_rejects_garbage(self):
        for value in ("", "a b", "a?b", "a/b/c"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_actor_id(value)


class TokenTests(unittest.TestCase):
    def test_missing_token(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(MissingTokenError) as caught:
                ShopifyProductsScraper()
        self.assertIn("APIFY_TOKEN", str(caught.exception))

    def test_token_comes_from_the_environment_and_never_shows(self):
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": TOKEN}):
            client = ShopifyProductsScraper()
        self.assertNotIn(TOKEN, repr(client))
        http = FakeHTTP((201, run_object(status="READY")))
        with http.patch():
            client.start({"storeUrls": ["a.com"]})
        call = http.call(0)
        self.assertEqual(call["authorization"], "Bearer " + TOKEN)
        self.assertNotIn(TOKEN, call["url"])


class RunTests(unittest.TestCase):
    def test_scrape_starts_waits_and_reads_the_dataset(self):
        rows = [PRODUCT, STORE]
        http = FakeHTTP(
            (201, run_object(status="READY")),
            (200, run_object(status="RUNNING")),
            (200, run_object(status="SUCCEEDED", statusMessage="Delivered 2 rows")),
            (200, rows, {"X-Apify-Pagination-Total": 2}),
        )
        client = make_client()
        seen = []
        with http.patch():
            result = client.scrape(
                ["allbirds.com"],
                max_products=5,
                max_total_charge_usd=0.5,
                memory_mbytes=1024,
                timeout_secs=600,
                on_status=lambda run: seen.append(run["status"]),
            )

        start = http.call(0)
        self.assertEqual(start["method"], "POST")
        self.assertEqual(start["path"], "/v2/acts/flash_scraper~shopify-store-scraper/runs")
        self.assertEqual(start["query"], {"maxTotalChargeUsd": "0.5", "memory": "1024", "timeout": "600"})
        self.assertEqual(start["json"], {"storeUrls": ["allbirds.com"], "maxProducts": 5})
        self.assertEqual(start["content_type"], "application/json")
        self.assertEqual(http.call(1)["path"], "/v2/actor-runs/run1")
        self.assertEqual(http.call(1)["query"], {"waitForFinish": "60"})
        items = http.call(3)
        self.assertEqual(items["path"], "/v2/datasets/ds1/items")
        self.assertEqual(items["query"], {"format": "json", "offset": "0", "limit": "1000"})
        for index in range(len(http.requests)):
            self.assertEqual(http.call(index)["authorization"], "Bearer " + TOKEN)
            self.assertNotIn(TOKEN, http.call(index)["url"])

        self.assertEqual(seen, ["READY", "RUNNING", "SUCCEEDED"])
        self.assertEqual(result.status, "SUCCEEDED")
        self.assertEqual(result.status_message, "Delivered 2 rows")
        self.assertEqual(result.items, rows)
        self.assertEqual(result.products, [PRODUCT])
        self.assertEqual(result.stores, [STORE])
        self.assertEqual(result.console_url, "https://console.apify.com/view/runs/run1")

    def test_a_failed_run_still_returns_the_rows_it_delivered(self):
        http = FakeHTTP(
            (201, run_object(status="RUNNING")),
            (200, run_object(status="FAILED")),
            (200, [PRODUCT], {"X-Apify-Pagination-Total": 1}),
        )
        with http.patch():
            result = make_client().scrape(["allbirds.com"])
        self.assertEqual(result.status, "FAILED")
        self.assertEqual(result.items, [PRODUCT])

    def test_dataset_pages(self):
        http = FakeHTTP(
            (200, [{"n": 1}, {"n": 2}], {"X-Apify-Pagination-Total": 3}),
            (200, [{"n": 3}], {"X-Apify-Pagination-Total": 3}),
        )
        with http.patch():
            rows = make_client().get_items("ds1", page_size=2)
        self.assertEqual(rows, [{"n": 1}, {"n": 2}, {"n": 3}])
        self.assertEqual(http.call(1)["query"], {"format": "json", "offset": "2", "limit": "2"})

    def test_a_full_page_asks_for_more_even_if_the_total_header_lags(self):
        http = FakeHTTP(
            (200, [{"n": 1}, {"n": 2}], {"X-Apify-Pagination-Total": 2}),
            (200, [{"n": 3}], {"X-Apify-Pagination-Total": 3}),
        )
        with http.patch():
            rows = make_client().get_items("ds1", page_size=2)
        self.assertEqual(rows, [{"n": 1}, {"n": 2}, {"n": 3}])

    def test_a_short_page_reads_on_while_the_total_header_says_more(self):
        http = FakeHTTP(
            (200, [{"n": 1}], {"X-Apify-Pagination-Total": 3}),
            (200, [{"n": 2}, {"n": 3}], {"X-Apify-Pagination-Total": 3}),
        )
        with http.patch():
            rows = make_client().get_items("ds1", page_size=5)
        self.assertEqual(rows, [{"n": 1}, {"n": 2}, {"n": 3}])
        self.assertEqual(http.call(1)["query"]["offset"], "1")

    def test_dataset_pages_without_a_total_header_stop_on_a_short_page(self):
        http = FakeHTTP((200, [{"n": 1}, {"n": 2}]), (200, []))
        with http.patch():
            rows = make_client().get_items("ds1", page_size=2)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(http.requests), 2)

    def test_max_wait_secs(self):
        http = FakeHTTP((200, run_object(status="RUNNING")))
        with http.patch(), self.assertRaises(RunWaitTimeout) as caught:
            make_client().wait("run1", max_wait_secs=0)
        self.assertEqual(http.call(0)["query"], {})
        self.assertIn("run1", str(caught.exception))

    def test_abort(self):
        http = FakeHTTP((200, run_object(status="ABORTING")))
        with http.patch():
            run = make_client().abort("run1")
        self.assertEqual((http.call(0)["method"], http.call(0)["path"]), ("POST", "/v2/actor-runs/run1/abort"))
        self.assertEqual(run["status"], "ABORTING")

    def test_another_actor_id(self):
        http = FakeHTTP((201, run_object(status="READY")))
        with http.patch():
            make_client(actor_id="someone/my-copy").start({"storeUrls": ["a.com"]})
        self.assertEqual(http.call(0)["path"], "/v2/acts/someone~my-copy/runs")


class SyncTests(unittest.TestCase):
    def test_sync_uses_run_sync_get_dataset_items(self):
        http = FakeHTTP((201, [PRODUCT, STORE]))
        client = make_client()
        with http.patch():
            result = client.scrape("allbirds.com", sync=True, max_products=5)
        call = http.call(0)
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["path"], "/v2/acts/flash_scraper~shopify-store-scraper/run-sync-get-dataset-items")
        self.assertEqual(call["query"], {"format": "json"})
        self.assertEqual(call["json"], {"storeUrls": ["allbirds.com"], "maxProducts": 5})
        self.assertEqual(http.timeouts[0], client.sync_request_timeout)
        self.assertGreater(client.sync_request_timeout, 300)
        self.assertEqual(result.items, [PRODUCT, STORE])
        self.assertIsNone(result.status)

    def test_http_408_raises_sync_timeout(self):
        error = {"error": {"type": "run-timeout-exceeded", "message": "Actor run exceeded the timeout of 300 seconds"}}
        http = FakeHTTP((408, error))
        with http.patch(), self.assertRaises(SyncTimeoutError) as caught:
            make_client().call_sync({"storeUrls": ["a.com"]})
        self.assertEqual(caught.exception.status, 408)
        self.assertIn("keeps going", str(caught.exception))
        self.assertEqual(len(http.requests), 1)


class HttpErrorTests(unittest.TestCase):
    def test_api_error_is_parsed_and_hides_the_token(self):
        error = {"error": {"type": "user-or-token-not-found", "message": "User was not found or token is not valid"}}
        http = FakeHTTP((401, error))
        with http.patch(), self.assertRaises(ApifyApiError) as caught:
            make_client().start({"storeUrls": ["a.com"]})
        self.assertEqual(caught.exception.status, 401)
        self.assertEqual(caught.exception.error_type, "user-or-token-not-found")
        self.assertNotIn(TOKEN, str(caught.exception))

    def test_non_json_error_body(self):
        http = FakeHTTP((502, b"<html>Bad gateway</html>"))
        client = make_client(max_retries=0)
        with http.patch(), self.assertRaises(ApifyApiError) as caught:
            client.get_run("run1")
        self.assertIn("Bad gateway", caught.exception.message)

    def test_get_is_retried_on_5xx_and_network_errors(self):
        http = FakeHTTP(
            (503, {"error": {"type": "server-error", "message": "try again"}}),
            urllib.error.URLError("connection reset"),
            (200, run_object(status="SUCCEEDED")),
        )
        client = make_client()
        with http.patch():
            run = client.get_run("run1")
        self.assertEqual(run["status"], "SUCCEEDED")
        self.assertEqual(len(client.sleeps), 2)

    def test_start_is_not_retried_on_a_server_error_or_a_network_error(self):
        for reply in ((500, {"error": {"type": "x", "message": "boom"}}), urllib.error.URLError("reset")):
            http = FakeHTTP(reply, (201, run_object()))
            with self.subTest(reply=reply), http.patch(), self.assertRaises(ApifyError):
                make_client().start({"storeUrls": ["a.com"]})
            self.assertEqual(len(http.requests), 1)

    def test_start_is_retried_when_rate_limited(self):
        http = FakeHTTP(
            (429, {"error": {"type": "rate-limit-exceeded", "message": "slow down"}}, {"Retry-After": "1"}),
            (201, run_object(status="READY")),
        )
        client = make_client()
        with http.patch():
            run = client.start({"storeUrls": ["a.com"]})
        self.assertEqual(run["status"], "READY")
        self.assertEqual(client.sleeps, [1.0])

    def test_gives_up_after_max_retries(self):
        http = FakeHTTP(*[(503, {"error": {"type": "x", "message": "down"}})] * 3)
        client = make_client(max_retries=2)
        with http.patch(), self.assertRaises(ApifyApiError):
            client.get_run("run1")
        self.assertEqual(len(http.requests), 3)


if __name__ == "__main__":
    unittest.main()
