import contextlib
import csv
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from shopify_products_scraper import cli

from .fake_http import FakeHTTP, run_object

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOKEN = "test-token-not-real"
ROWS = [
    {"store": "https://www.example-store.com", "title": "Wool Runner", "tags": ["mens", "wool"], "price_min": 98.0,
     "in_stock": True},
    {"store": "https://www.example-store.com", "record_type": "store", "store_currency": "USD"},
]


def run_cli(argv, env=None, stdout=None):
    """Run cli.main in-process; return (exit code, stdout, stderr)."""
    stdout, stderr = stdout or io.StringIO(), io.StringIO()
    environ = {"APIFY_TOKEN": TOKEN} if env is None else env
    with mock.patch.dict(os.environ, environ, clear=True), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(
        stderr
    ):
        try:
            code = cli.main(argv)
        except SystemExit as exc:  # argparse errors and --help
            code = exc.code
    return code, stdout.getvalue() if isinstance(stdout, io.StringIO) else None, stderr.getvalue()


def legacy_stdout():
    """A stdout like a redirected one on Windows with Python 3.14 or older: a cp1252 code page."""
    raw = io.BytesIO()
    return raw, io.TextIOWrapper(raw, encoding="cp1252", newline="")


def no_network(*args, **kwargs):
    raise AssertionError("this test must not call the network")


class HelpTests(unittest.TestCase):
    def test_python_m_help(self):
        env = {key: value for key, value in os.environ.items() if key != "APIFY_TOKEN"}
        done = subprocess.run(
            [sys.executable, "-m", "shopify_products_scraper", "--help"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("usage: python -m shopify_products_scraper", done.stdout)
        self.assertIn("APIFY_TOKEN", done.stdout)
        self.assertIn("--max-products", done.stdout)


class DryRunTests(unittest.TestCase):
    def test_dry_run_needs_no_token_and_no_network(self):
        with mock.patch("urllib.request.urlopen", no_network):
            code, out, _ = run_cli(["allbirds.com", "--max-products", "5", "--variants", "--dry-run"], env={})
        self.assertEqual(code, 0)
        printed = json.loads(out)
        self.assertEqual(printed["actor"], "flash_scraper~shopify-store-scraper")
        self.assertEqual(printed["input"], {"storeUrls": ["allbirds.com"], "maxProducts": 5, "oneRowPerVariant": True})

    def test_every_flag_maps_to_the_actor_input(self):
        code, out, _ = run_cli(
            [
                "https://www.example-store.com/collections/sale",
                "--max-products", "0",
                "--description", "both",
                "--currency",
                "--no-store-profile",
                "--collections",
                "--only-changed",
                "--webhook-url", "https://hooks.example.com/x",
                "--market", "DE",
                "--input-json", '{"proxyConfiguration": {"useApifyProxy": true}}',
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(out)["input"],
            {
                "storeUrls": ["https://www.example-store.com/collections/sale"],
                "maxProducts": 0,
                "descriptionFormat": "both",
                "webhookUrl": "https://hooks.example.com/x",
                "market": "DE",
                "onlyChangedProducts": True,
                "includeStoreProfile": False,
                "includeCollections": True,
                "includeCurrency": True,
                "proxyConfiguration": {"useApifyProxy": True},
            },
        )

    def test_find_stores_flags(self):
        code, out, _ = run_cli(
            ["--niche", "coffee", "--niche", "candle", "--max-stores", "20", "--store-country", "US",
             "--min-products", "10", "--require-email", "--dry-run"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(out)["input"],
            {"nicheKeywords": ["coffee", "candle"], "maxStores": 20, "storeCountry": ["US"], "minProducts": 10,
             "requireEmail": True},
        )

    def test_bad_arguments_exit_2(self):
        for argv in (["--dry-run"], ["a.com", "--niche", "coffee", "--dry-run"], ["a.com", "--input-json", "[1]"],
                     ["a.com", "--max-products", "-3"], ["a.com", "--max-charge-usd", "0"], ["a.com", "--memory", "64"],
                     ["a.com", "--timeout", "0"]):
            with self.subTest(argv=argv):
                with mock.patch("urllib.request.urlopen", no_network):
                    code, _, _ = run_cli(argv)
                self.assertEqual(code, 2)


class RunTests(unittest.TestCase):
    def test_missing_token_exits_2_without_calling_the_api(self):
        with mock.patch("urllib.request.urlopen", no_network):
            code, _, err = run_cli(["allbirds.com"], env={})
        self.assertEqual(code, 2)
        self.assertIn("APIFY_TOKEN", err)

    def test_json_to_a_file(self):
        http = FakeHTTP(
            (201, run_object(status="READY")),
            (200, run_object(status="SUCCEEDED", statusMessage="Delivered 2 rows")),
            (200, ROWS, {"X-Apify-Pagination-Total": 2}),
        )
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "rows.json")
            with http.patch():
                code, out, err = run_cli(["allbirds.com", "--max-products", "5", "-o", target])
            with open(target, encoding="utf-8") as handle:
                written = json.load(handle)
        self.assertEqual(code, 0, err)
        self.assertEqual(written, ROWS)
        self.assertEqual(out, "")
        self.assertIn("Started run run1", err)
        self.assertIn("Delivered 2 rows", err)
        self.assertNotIn(TOKEN, err)
        self.assertEqual(http.call(0)["json"], {"storeUrls": ["allbirds.com"], "maxProducts": 5})

    def test_csv_to_stdout(self):
        http = FakeHTTP(
            (201, run_object(status="READY")),
            (200, run_object(status="SUCCEEDED")),
            (200, ROWS, {"X-Apify-Pagination-Total": 2}),
        )
        with http.patch():
            code, out, _ = run_cli(["allbirds.com", "--format", "csv"])
        self.assertEqual(code, 0)
        table = list(csv.DictReader(io.StringIO(out)))
        self.assertEqual(
            list(table[0].keys()), ["store", "title", "tags", "price_min", "in_stock", "record_type", "store_currency"]
        )
        self.assertEqual(json.loads(table[0]["tags"]), ["mens", "wool"])
        self.assertEqual(table[0]["in_stock"], "true")
        self.assertEqual(table[1]["record_type"], "store")
        self.assertEqual(table[1]["title"], "")

    def test_jsonl(self):
        http = FakeHTTP((201, ROWS))
        with http.patch():
            code, out, _ = run_cli(["allbirds.com", "--sync", "--format", "jsonl"])
        self.assertEqual(code, 0)
        self.assertEqual([json.loads(line) for line in out.splitlines()], ROWS)
        self.assertTrue(http.call(0)["path"].endswith("/run-sync-get-dataset-items"))

    def test_a_failed_run_exits_1_and_still_writes_its_rows(self):
        http = FakeHTTP(
            (201, run_object(status="RUNNING")),
            (200, run_object(status="TIMED-OUT")),
            (200, ROWS[:1], {"X-Apify-Pagination-Total": 1}),
        )
        with http.patch():
            code, out, err = run_cli(["allbirds.com"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), ROWS[:1])
        self.assertIn("TIMED-OUT", err)

    def test_an_api_error_while_waiting_names_the_run(self):
        http = FakeHTTP(
            (201, run_object(status="READY")),
            *[(503, {"error": {"type": "server-error", "message": "down"}})] * 5,
        )
        with http.patch(), mock.patch("time.sleep"):
            code, _, err = run_cli(["allbirds.com"])
        self.assertEqual(code, 1)
        self.assertIn("Run run1 may still be running", err)

    def test_an_api_error_exits_1(self):
        http = FakeHTTP((402, {"error": {"type": "not-enough-usage-to-run-paid-actor", "message": "No credit left"}}))
        with http.patch():
            code, out, err = run_cli(["allbirds.com"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("No credit left", err)


class LegacyCodePageTests(unittest.TestCase):
    """Rows hold text such as "The world’s most comfortable shoes" and emoji; a cp1252 stdout must not
    crash after the run was billed, or write bytes that are not UTF-8."""

    ROWS = [
        dict(ROWS[0], title="Wool Runner – “Natural” 🐑"),
        dict(ROWS[1], store_description="The world’s best"),
    ]

    def run_to_legacy_stdout(self, *extra):
        http = FakeHTTP(
            (201, run_object(status="READY")),
            (200, run_object(status="SUCCEEDED")),
            (200, self.ROWS, {"X-Apify-Pagination-Total": 2}),
        )
        raw, legacy = legacy_stdout()
        with http.patch():
            code, _, err = run_cli(["allbirds.com", *extra], stdout=legacy)
        legacy.flush()
        self.assertEqual(code, 0, err)
        return raw.getvalue().decode("utf-8")

    def test_json(self):
        self.assertEqual(json.loads(self.run_to_legacy_stdout()), self.ROWS)

    def test_csv(self):
        table = list(csv.DictReader(io.StringIO(self.run_to_legacy_stdout("--format", "csv"))))
        self.assertEqual(table[0]["title"], "Wool Runner – “Natural” 🐑")
        self.assertEqual(table[1]["store_description"], "The world’s best")


if __name__ == "__main__":
    unittest.main()
