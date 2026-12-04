"""Command line: export Shopify products to JSON, JSON Lines or CSV through the Shopify Scraper Actor.

The run happens on Apify under your own account (APIFY_TOKEN), and Apify bills that account.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from typing import Any, Dict, List, Optional, Sequence, TextIO

from ._version import __version__
from .client import (
    ACTOR_ID,
    ACTOR_URL,
    API_BASE,
    CONSOLE_RUN_URL,
    DESCRIPTION_FORMATS,
    ApifyError,
    MissingTokenError,
    ShopifyProductsScraper,
    _run_params,
    build_input,
)

DESCRIPTION = (
    "Export a Shopify store's products (its public products.json feed) to JSON, JSON Lines or CSV:\n"
    "titles, vendors, prices, variants, SKUs, in-stock flags and images, plus one store profile row.\n"
    "\n"
    "This tool runs the Shopify Scraper Actor (flash_scraper/shopify-store-scraper) on Apify with\n"
    "your own API token, read from the APIFY_TOKEN environment variable. Apify bills your Apify\n"
    "account per result. Pricing: " + ACTOR_URL + "/pricing"
)

EPILOG = """examples:
  %(prog)s allbirds.com --max-products 5 -o allbirds.json
  %(prog)s allbirds.com --variants --format csv -o variants.csv
  %(prog)s https://www.example-store.com/collections/sale --max-products 0
  %(prog)s store-one.example.com --max-products 0 --only-changed    (price & stock monitor)
  %(prog)s --niche coffee --max-stores 20 --format csv              (find Shopify stores)
  %(prog)s allbirds.com --dry-run                                   (print the input, no API call)

Progress goes to stderr, rows to stdout or --output.
Exit codes: 0 the run SUCCEEDED, 1 the run did not succeed or the API failed
(rows it delivered are still written), 2 bad arguments or no APIFY_TOKEN, 130 interrupted.
"""


def build_parser(prog: Optional[str] = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "stores",
        nargs="*",
        metavar="STORE_URL",
        help="Shopify store URLs or bare domains (catalog mode); a collection URL exports only that collection",
    )

    catalog = parser.add_argument_group("catalog mode (store URLs)")
    catalog.add_argument(
        "--max-products",
        type=int,
        metavar="N",
        help="products per store; 0 = the whole catalog, up to the 25,000 Shopify's public feed serves "
        "(Actor default: 50)",
    )
    catalog.add_argument("--variants", action="store_true", help="one row per variant (SKU, price, compare_at_price)")
    catalog.add_argument(
        "--description",
        choices=DESCRIPTION_FORMATS,
        help="add product descriptions: text, html (body_html) or both (Actor default: none)",
    )
    catalog.add_argument("--currency", action="store_true", help="add a currency column (ISO code) to every row")
    catalog.add_argument(
        "--no-store-profile",
        action="store_true",
        help="skip the extra store profile row per store (record_type: store)",
    )
    catalog.add_argument("--collections", action="store_true", help="add the store's collections to the store row")
    catalog.add_argument(
        "--only-changed",
        action="store_true",
        help="price & stock monitor: the first run is a baseline, later runs deliver only changes",
    )
    catalog.add_argument(
        "--webhook-url",
        metavar="URL",
        help="after a run that delivers rows, POST a digest to this Slack, Discord or other webhook URL",
    )

    finder = parser.add_argument_group("find-stores mode (instead of store URLs)")
    finder.add_argument(
        "--niche",
        action="append",
        metavar="KEYWORD",
        help="find popular Shopify stores whose web address contains this word (repeatable)",
    )
    finder.add_argument("--max-stores", type=int, metavar="N", help="stop after N confirmed stores, 1-500 (default 50)")
    finder.add_argument(
        "--store-country",
        action="append",
        metavar="CC",
        help="keep only stores in this ISO-2 country (repeatable)",
    )
    finder.add_argument("--min-products", type=int, metavar="N", help="keep only stores with at least N products")
    finder.add_argument("--require-email", action="store_true", help="keep only stores with a public email")
    finder.add_argument("--no-contacts", action="store_true", help="do not collect public emails")

    both = parser.add_argument_group("both modes")
    both.add_argument("--market", metavar="CC", help="two-letter market to price in, e.g. US, GB, DE (Actor default: US)")
    both.add_argument(
        "--input-json",
        metavar="JSON",
        help="extra Actor input fields as a JSON object, merged last, e.g. '{\"proxyConfiguration\": {...}}'",
    )

    run = parser.add_argument_group("run options")
    run.add_argument(
        "--max-charge-usd",
        type=float,
        metavar="USD",
        help="cap what this run may charge your Apify account (maxTotalChargeUsd)",
    )
    run.add_argument("--memory", type=int, metavar="MB", help="run memory in MB (Actor default: 512)")
    run.add_argument("--timeout", type=int, metavar="SECS", help="run timeout in seconds (Actor default: 3600)")
    run.add_argument(
        "--sync",
        action="store_true",
        help="one request to Apify's run-sync endpoint: it gives up after 300 s and returns rows only",
    )
    run.add_argument(
        "--actor",
        default=ACTOR_ID,
        metavar="ID",
        help="Actor to run (default: %(default)s); a copy you own works too",
    )
    run.add_argument("--dry-run", action="store_true", help="print the Actor input and exit without calling Apify")

    out = parser.add_argument_group("output")
    out.add_argument("--format", choices=("json", "jsonl", "csv"), default="json", help="default: json")
    out.add_argument("-o", "--output", metavar="FILE", help="write rows to FILE instead of stdout")
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    return parser


def input_from_args(args: argparse.Namespace) -> Dict[str, Any]:
    extra = None
    if args.input_json:
        extra = json.loads(args.input_json)
        if not isinstance(extra, dict):
            raise ValueError("--input-json must be a JSON object")
    return build_input(
        args.stores or None,
        max_products=args.max_products,
        one_row_per_variant=True if args.variants else None,
        description_format=args.description,
        only_changed_products=True if args.only_changed else None,
        webhook_url=args.webhook_url,
        include_store_profile=False if args.no_store_profile else None,
        include_collections=True if args.collections else None,
        market=args.market,
        include_currency=True if args.currency else None,
        niche_keywords=args.niche,
        max_stores=args.max_stores,
        include_contacts=False if args.no_contacts else None,
        store_country=args.store_country,
        min_products=args.min_products,
        require_email=True if args.require_email else None,
        extra=extra,
    )


def prefer_utf8(stream: TextIO) -> None:
    """Switch a real text stream (stdout) to UTF-8 before rows are written to it.

    Rows carry text such as "’" and emoji from store data, and on Windows (Python 3.14 or older) a
    redirected stdout defaults to a legacy code page such as cp1252: that text would then not be valid
    UTF-8, and an emoji would crash the command after the run was billed.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "").replace("_", "")
    if reconfigure is not None and encoding != "utf8":
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):  # pragma: no cover - a stream that cannot switch keeps its own
            pass


def write_rows(rows: List[Dict[str, Any]], fmt: str, stream: TextIO) -> None:
    if fmt == "json":
        json.dump(rows, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    elif fmt == "jsonl":
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    elif fmt == "csv":
        columns: Dict[str, None] = {}
        for row in rows:  # the union of every row's columns, in first-seen order
            for key in row:
                columns.setdefault(key, None)
        writer = csv.DictWriter(stream, fieldnames=list(columns), extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _csv_cell(value) for key, value in row.items()})
    else:
        raise ValueError(f"unknown format {fmt!r}")


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def main(argv: Optional[Sequence[str]] = None, prog: Optional[str] = None) -> int:
    parser = build_parser(prog)
    args = parser.parse_args(argv)
    try:
        run_input = input_from_args(args)
        _run_params(args.max_charge_usd, args.memory, args.timeout, None)  # validate before anything runs
    except ValueError as exc:  # json.JSONDecodeError is a ValueError too
        parser.error(str(exc))

    if args.dry_run:
        print(json.dumps({"actor": args.actor, "api": API_BASE, "input": run_input}, indent=2))
        return 0

    try:
        scraper = ShopifyProductsScraper(actor_id=args.actor)
    except MissingTokenError as exc:
        _say(f"error: {exc}")
        return 2
    except ValueError as exc:
        parser.error(str(exc))

    run_options = dict(max_total_charge_usd=args.max_charge_usd, memory_mbytes=args.memory, timeout_secs=args.timeout)
    run_id = None
    status = None
    try:
        if args.sync:
            _say(f"Running {scraper.actor_id} on Apify (sync, gives up after 300 s)...")
            rows = scraper.call_sync(run_input, **run_options)
        else:
            run = scraper.start(run_input, **run_options)
            run_id = run["id"]
            _say(f"Started run {run_id}: {CONSOLE_RUN_URL.format(run_id=run_id)}")
            seen = [None]

            def on_status(current: Dict[str, Any]) -> None:
                key = (current.get("status"), current.get("statusMessage"))
                if key != seen[0]:
                    seen[0] = key
                    message = current.get("statusMessage")
                    _say(f"  {current.get('status')}" + (f": {message}" if message else ""))

            run = scraper.wait(run_id, on_status=on_status)
            status = run.get("status")
            rows = scraper.get_items(run["defaultDatasetId"])
    except KeyboardInterrupt:
        if run_id:
            _say(
                f"\nInterrupted. Run {run_id} keeps running on Apify (and billing) until it ends; "
                f"abort it at {CONSOLE_RUN_URL.format(run_id=run_id)}"
            )
        else:
            _say("\nInterrupted. A run that already started keeps going on Apify; see Runs in Apify Console.")
        return 130
    except ApifyError as exc:
        _say(f"error: {exc}")
        if run_id:
            _say(f"Run {run_id} may still be running on Apify: {CONSOLE_RUN_URL.format(run_id=run_id)}")
        return 1

    try:
        if args.output and args.output != "-":
            with open(args.output, "w", encoding="utf-8", newline="") as handle:
                write_rows(rows, args.format, handle)
            _say(f"Wrote {len(rows)} rows to {args.output}")
        else:
            prefer_utf8(sys.stdout)
            write_rows(rows, args.format, sys.stdout)
            _say(f"{len(rows)} rows")
    except OSError as exc:
        _say(f"error: could not write {args.output}: {exc}")
        return 1

    if status is not None and status != "SUCCEEDED":
        _say(f"The run ended {status}; the rows above are what it delivered before it stopped.")
        return 1
    return 0


__all__ = ["build_parser", "input_from_args", "main", "prefer_utf8", "write_rows"]
