"""Keep the README, the examples and the package metadata honest with each other."""

import json
import os
import pathlib
import re
import unittest
from unittest import mock

from shopify_products_scraper import __version__
from shopify_products_scraper.cli import build_parser

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRODUCT_COLUMNS = {
    "store", "product_id", "title", "handle", "url", "vendor", "product_type", "tags", "image", "images_count",
    "created_at", "published_at", "updated_at", "variants_count", "price_min", "price_max", "in_stock",
}


class ExampleOutputTests(unittest.TestCase):
    def setUp(self):
        with open(ROOT / "examples" / "allbirds_products.json", encoding="utf-8") as handle:
            self.rows = json.load(handle)

    def test_one_store_row_and_five_product_rows(self):
        stores = [row for row in self.rows if row.get("record_type") == "store"]
        products = [row for row in self.rows if "record_type" not in row]
        self.assertEqual(len(stores), 1)
        self.assertEqual(len(products), 5)
        for row in products:
            self.assertEqual(set(row), PRODUCT_COLUMNS)
            self.assertIsInstance(row["price_min"], (int, float))
            self.assertIsInstance(row["in_stock"], bool)
        self.assertIn("published_products_count", stores[0])
        self.assertTrue(stores[0]["myshopify_domain"].endswith(".myshopify.com"))

    def test_readme_shows_rows_from_the_example_file(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        blocks = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", readme, re.S)]
        self.assertTrue(blocks)
        for block in blocks:
            self.assertIn(block, self.rows)


class ReadmeTests(unittest.TestCase):
    def setUp(self):
        self.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_links_the_actor_and_its_pricing(self):
        self.assertIn("https://apify.com/flash_scraper/shopify-store-scraper", self.readme)
        self.assertIn("https://apify.com/flash_scraper/shopify-store-scraper/pricing", self.readme)
        self.assertIn("APIFY_TOKEN", self.readme)

    def test_quickstart_file_is_the_readme_snippet_and_ten_lines(self):
        snippet = (ROOT / "examples" / "quickstart_apify_client.py").read_text(encoding="utf-8")
        self.assertLessEqual(len(snippet.splitlines()), 10)
        self.assertIn("```python\n" + snippet + "```", self.readme)

    def test_usage_block_matches_the_cli(self):
        with mock.patch.dict(os.environ, {"COLUMNS": "80"}):
            usage = build_parser("python -m shopify_products_scraper").format_usage()
        self.assertIn("```text\n" + usage + "```", self.readme)


class MetadataTests(unittest.TestCase):
    def test_pyproject_version_matches_the_package(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn(f'version = "{__version__}"', pyproject)

    def test_github_meta(self):
        meta = json.loads((ROOT / "GITHUB_META.json").read_text(encoding="utf-8"))
        self.assertLessEqual(len(meta["description"]), 160)
        self.assertTrue(5 <= len(meta["topics"]) <= 8)
        for topic in meta["topics"]:
            self.assertRegex(topic, r"^[a-z0-9][a-z0-9-]{0,49}$")


if __name__ == "__main__":
    unittest.main()
