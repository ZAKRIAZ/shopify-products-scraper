"""Dependency-free Python client for the Shopify Scraper Actor on Apify.

This module does not scrape Shopify by itself. It starts the Actor
``flash_scraper/shopify-store-scraper`` on Apify with *your* Apify API token,
waits for the run and reads the rows from the run's dataset. The run happens in
Apify's cloud under your Apify account, and Apify bills that account.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Tuple, Union

from ._version import __version__

ACTOR_ID = "flash_scraper~shopify-store-scraper"
ACTOR_URL = "https://apify.com/flash_scraper/shopify-store-scraper"
API_BASE = "https://api.apify.com/v2"
TOKEN_ENV = "APIFY_TOKEN"
TOKEN_HELP_URL = "https://console.apify.com/settings/integrations"
CONSOLE_RUN_URL = "https://console.apify.com/view/runs/{run_id}"

TERMINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"})
DESCRIPTION_FORMATS = ("none", "text", "html", "both")
SYNC_LIMIT_SECS = 300  # Apify's run-sync endpoints answer HTTP 408 after this many seconds
MAX_WAIT_PER_POLL = 60  # the API's ceiling for ?waitForFinish

_RETRY_GET = frozenset({429, 500, 502, 503, 504})
_RETRY_POST = frozenset({429})  # a rate-limited start was refused, so retrying cannot start a second run
_ACTOR_ID_RE = re.compile(r"^[A-Za-z0-9._-]+(~[A-Za-z0-9._-]+)?$")
_USER_AGENT = "shopify-products-scraper-python/" + __version__

StrList = Union[str, Iterable[str], None]
StatusCallback = Callable[[Dict[str, Any]], None]


class ApifyError(Exception):
    """Base class for every error raised by this package."""


class MissingTokenError(ApifyError):
    """No Apify API token was passed and APIFY_TOKEN is not set."""


class ApifyApiError(ApifyError):
    """The Apify API answered with an HTTP error."""

    def __init__(self, status: int, error_type: str, message: str, method: str, path: str) -> None:
        self.status = status
        self.error_type = error_type
        self.message = message
        self.method = method
        self.path = path
        super().__init__(f"{method} {path} -> HTTP {status} {error_type}: {message}")


class SyncTimeoutError(ApifyApiError):
    """HTTP 408 from the run-sync endpoint: the run took longer than the 300 s it waits.

    The run itself keeps going on Apify, and its rows are still billed. Use
    ``scrape()`` without ``sync=True`` (start, then wait) for long runs."""


class RunWaitTimeout(ApifyError):
    """``max_wait_secs`` ran out before the run finished. The run keeps going on Apify."""

    def __init__(self, run: Mapping[str, Any]) -> None:
        self.run = dict(run)
        run_id = self.run.get("id")
        super().__init__(
            f"run {run_id} is still {self.run.get('status')}; it keeps running on Apify: "
            + CONSOLE_RUN_URL.format(run_id=run_id)
        )


@dataclass
class RunResult:
    """Rows from one Actor run, plus the Apify run object (``run`` is None after a sync call)."""

    items: List[Dict[str, Any]]
    run: Optional[Dict[str, Any]] = None

    @property
    def run_id(self) -> Optional[str]:
        return (self.run or {}).get("id")

    @property
    def status(self) -> Optional[str]:
        """SUCCEEDED, FAILED, TIMED-OUT or ABORTED; None after a sync call (that endpoint returns rows only)."""
        return (self.run or {}).get("status")

    @property
    def status_message(self) -> Optional[str]:
        """The Actor's own summary: rows delivered, stores skipped and why."""
        return (self.run or {}).get("statusMessage")

    @property
    def dataset_id(self) -> Optional[str]:
        return (self.run or {}).get("defaultDatasetId")

    @property
    def console_url(self) -> Optional[str]:
        return CONSOLE_RUN_URL.format(run_id=self.run_id) if self.run_id else None

    @property
    def products(self) -> List[Dict[str, Any]]:
        """Product or variant rows (every row that is not a store row)."""
        return [row for row in self.items if row.get("record_type") not in ("store", "store_lead")]

    @property
    def stores(self) -> List[Dict[str, Any]]:
        """Store profile rows (``record_type`` ``store``) and find-stores rows (``store_lead``)."""
        return [row for row in self.items if row.get("record_type") in ("store", "store_lead")]


def normalize_actor_id(actor_id: str) -> str:
    """Accept ``user/name``, ``user~name``, an Actor ID or an apify.com Actor URL; return the API form."""
    value = (actor_id or "").strip()
    if value.startswith(("https://", "http://")):
        parsed = urllib.parse.urlparse(value)
        parts = [part for part in parsed.path.split("/") if part]
        if parsed.netloc.endswith("apify.com") and len(parts) >= 2:
            value = parts[0] + "~" + parts[1]
    value = value.replace("/", "~")
    if not _ACTOR_ID_RE.match(value):
        raise ValueError(f"not an Apify Actor ID or name: {actor_id!r}")
    return value


def build_input(
    store_urls: StrList = None,
    *,
    max_products: Optional[int] = None,
    one_row_per_variant: Optional[bool] = None,
    description_format: Optional[str] = None,
    only_changed_products: Optional[bool] = None,
    webhook_url: Optional[str] = None,
    include_store_profile: Optional[bool] = None,
    include_collections: Optional[bool] = None,
    market: Optional[str] = None,
    include_currency: Optional[bool] = None,
    niche_keywords: StrList = None,
    max_stores: Optional[int] = None,
    include_contacts: Optional[bool] = None,
    store_country: StrList = None,
    min_products: Optional[int] = None,
    require_email: Optional[bool] = None,
    proxy_configuration: Optional[Mapping[str, Any]] = None,
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the Actor's run input from Python arguments.

    Only the arguments you pass are sent; every other field keeps the Actor's own
    default (for example ``maxProducts`` 50 and one store profile row per store).
    ``store_urls`` starts a catalog run; ``niche_keywords`` starts a find-stores run.
    ``extra`` is merged last, for any input field this function does not name.
    """
    stores = _as_list(store_urls)
    niche = _as_list(niche_keywords)
    if stores and niche:
        raise ValueError(
            "store_urls (catalog mode) and niche_keywords (find-stores mode) start different modes: pass one of them"
        )
    if not stores and not niche:
        raise ValueError("pass at least one store URL (catalog mode) or one niche keyword (find-stores mode)")

    run_input: Dict[str, Any] = {}
    if stores:
        run_input["storeUrls"] = stores
    if niche:
        run_input["nicheKeywords"] = niche
    if max_products is not None:
        run_input["maxProducts"] = _int(max_products, "max_products", minimum=0)
    if description_format is not None:
        if description_format not in DESCRIPTION_FORMATS:
            raise ValueError(f"description_format must be one of {', '.join(DESCRIPTION_FORMATS)}")
        run_input["descriptionFormat"] = description_format
    if webhook_url:
        run_input["webhookUrl"] = str(webhook_url).strip()
    if market:
        run_input["market"] = str(market).strip()
    if max_stores is not None:
        run_input["maxStores"] = _int(max_stores, "max_stores", minimum=1, maximum=500)
    countries = _as_list(store_country)
    if countries:
        run_input["storeCountry"] = countries
    if min_products is not None:
        run_input["minProducts"] = _int(min_products, "min_products", minimum=0)
    flags = (
        ("oneRowPerVariant", one_row_per_variant),
        ("onlyChangedProducts", only_changed_products),
        ("includeStoreProfile", include_store_profile),
        ("includeCollections", include_collections),
        ("includeCurrency", include_currency),
        ("includeContacts", include_contacts),
        ("requireEmail", require_email),
    )
    for key, value in flags:
        if value is not None:
            run_input[key] = bool(value)
    if proxy_configuration is not None:
        run_input["proxyConfiguration"] = dict(proxy_configuration)
    if extra:
        run_input.update(extra)
    return run_input


class ShopifyProductsScraper:
    """Run the Shopify Scraper Actor on Apify with your own API token and read its rows.

    >>> scraper = ShopifyProductsScraper()            # reads APIFY_TOKEN
    >>> result = scraper.scrape(["allbirds.com"], max_products=5)
    >>> result.status, len(result.items)
    """

    def __init__(
        self,
        token: Optional[str] = None,
        *,
        actor_id: str = ACTOR_ID,
        api_base: str = API_BASE,
        request_timeout: float = 90.0,
        sync_request_timeout: float = SYNC_LIMIT_SECS + 60.0,
        max_retries: int = 4,
    ) -> None:
        token = (token or os.environ.get(TOKEN_ENV) or "").strip()
        if not token:
            raise MissingTokenError(
                f"No Apify API token: set the {TOKEN_ENV} environment variable "
                f"(create a token at {TOKEN_HELP_URL}). Apify bills runs to the account that owns the token."
            )
        self._token = token
        self.actor_id = normalize_actor_id(actor_id)
        self.api_base = api_base.rstrip("/")
        self.request_timeout = request_timeout
        self.sync_request_timeout = sync_request_timeout
        self.max_retries = max(0, int(max_retries))
        self._sleep: Callable[[float], None] = time.sleep

    def __repr__(self) -> str:  # never shows the token
        return f"{type(self).__name__}(actor_id={self.actor_id!r})"

    # ----- high level -------------------------------------------------------------------------

    def scrape(
        self,
        store_urls: StrList = None,
        *,
        sync: bool = False,
        max_total_charge_usd: Optional[float] = None,
        memory_mbytes: Optional[int] = None,
        timeout_secs: Optional[int] = None,
        build: Optional[str] = None,
        max_wait_secs: Optional[float] = None,
        on_status: Optional[StatusCallback] = None,
        **input_options: Any,
    ) -> RunResult:
        """Build the input (see ``build_input``), run the Actor, wait, and return its rows.

        ``sync=True`` uses Apify's run-sync endpoint: one request, but it gives up after
        300 seconds (``SyncTimeoutError``) while the run keeps going, and it returns rows only.
        """
        run_input = build_input(store_urls, **input_options)
        run_options = dict(
            max_total_charge_usd=max_total_charge_usd, memory_mbytes=memory_mbytes, timeout_secs=timeout_secs, build=build
        )
        if sync:
            return RunResult(items=self.call_sync(run_input, **run_options))
        return self.call(run_input, max_wait_secs=max_wait_secs, on_status=on_status, **run_options)

    def call(
        self,
        run_input: Mapping[str, Any],
        *,
        max_total_charge_usd: Optional[float] = None,
        memory_mbytes: Optional[int] = None,
        timeout_secs: Optional[int] = None,
        build: Optional[str] = None,
        max_wait_secs: Optional[float] = None,
        on_status: Optional[StatusCallback] = None,
    ) -> RunResult:
        """Start a run with a raw input dict, wait for it to finish, then read every row of its dataset.

        Rows a FAILED or TIMED-OUT run delivered before it stopped are returned too (they were billed);
        check ``result.status``."""
        run = self.start(
            run_input,
            max_total_charge_usd=max_total_charge_usd,
            memory_mbytes=memory_mbytes,
            timeout_secs=timeout_secs,
            build=build,
        )
        if on_status:
            on_status(run)
        run = self.wait(run["id"], max_wait_secs=max_wait_secs, on_status=on_status)
        return RunResult(items=self.get_items(run["defaultDatasetId"]), run=run)

    def call_sync(
        self,
        run_input: Mapping[str, Any],
        *,
        max_total_charge_usd: Optional[float] = None,
        memory_mbytes: Optional[int] = None,
        timeout_secs: Optional[int] = None,
        build: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """One request to ``run-sync-get-dataset-items``: runs the Actor and returns its rows."""
        params = _run_params(max_total_charge_usd, memory_mbytes, timeout_secs, build)
        params["format"] = "json"
        path = f"/acts/{self.actor_id}/run-sync-get-dataset-items"
        try:
            _, _, raw = self._request("POST", path, params=params, body=dict(run_input), timeout=self.sync_request_timeout)
        except ApifyApiError as exc:
            if exc.status == 408:
                raise SyncTimeoutError(
                    exc.status,
                    exc.error_type,
                    exc.message + " (the run keeps going on Apify and its rows are billed; for long runs "
                    "start the run and wait for it instead of using the sync endpoint)",
                    exc.method,
                    exc.path,
                ) from None
            raise
        rows = _loads(raw, "POST", path)
        if not isinstance(rows, list):
            raise ApifyError(f"POST {path}: expected a JSON array of rows")
        return rows

    # ----- low level --------------------------------------------------------------------------

    def start(
        self,
        run_input: Mapping[str, Any],
        *,
        max_total_charge_usd: Optional[float] = None,
        memory_mbytes: Optional[int] = None,
        timeout_secs: Optional[int] = None,
        build: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Start one run and return the Apify run object at once (status READY or RUNNING)."""
        params = _run_params(max_total_charge_usd, memory_mbytes, timeout_secs, build)
        return self._json("POST", f"/acts/{self.actor_id}/runs", params=params, body=dict(run_input))["data"]

    def get_run(self, run_id: str, *, wait_secs: int = 0) -> Dict[str, Any]:
        """Read a run object; ``wait_secs`` (at most 60) lets the API hold the reply until the run finishes."""
        wait_secs = max(0, min(MAX_WAIT_PER_POLL, int(wait_secs)))
        params = {"waitForFinish": wait_secs} if wait_secs else None
        return self._json("GET", f"/actor-runs/{_segment(run_id)}", params=params)["data"]

    def wait(
        self,
        run_id: str,
        *,
        max_wait_secs: Optional[float] = None,
        on_status: Optional[StatusCallback] = None,
    ) -> Dict[str, Any]:
        """Poll until the run is SUCCEEDED, FAILED, TIMED-OUT or ABORTED and return the run object.

        Waits indefinitely unless ``max_wait_secs`` is set (then ``RunWaitTimeout``)."""
        started = time.monotonic()
        while True:
            wait_secs = MAX_WAIT_PER_POLL
            if max_wait_secs is not None:
                wait_secs = max(0, min(MAX_WAIT_PER_POLL, int(max_wait_secs - (time.monotonic() - started))))
            polled_at = time.monotonic()
            run = self.get_run(run_id, wait_secs=wait_secs)
            if on_status:
                on_status(run)
            if run.get("status") in TERMINAL_STATUSES:
                return run
            if max_wait_secs is not None and time.monotonic() - started >= max_wait_secs:
                raise RunWaitTimeout(run)
            if time.monotonic() - polled_at < 1.0:  # the API answered at once: do not hammer it
                self._sleep(2.0)

    def abort(self, run_id: str) -> Dict[str, Any]:
        """Abort a run (rows it already delivered stay in its dataset and stay billed)."""
        return self._json("POST", f"/actor-runs/{_segment(run_id)}/abort")["data"]

    def iter_items(self, dataset_id: str, *, page_size: int = 1000) -> Iterator[Dict[str, Any]]:
        """Yield every row of a dataset, reading it in pages."""
        page_size = _int(page_size, "page_size", minimum=1)
        path = f"/datasets/{_segment(dataset_id)}/items"
        offset = 0
        while True:
            _, headers, raw = self._request("GET", path, params={"format": "json", "offset": offset, "limit": page_size})
            page = _loads(raw, "GET", path)
            if not isinstance(page, list):
                raise ApifyError(f"GET {path}: expected a JSON array of rows")
            if not page:
                return
            for row in page:
                yield row
            offset += len(page)
            # A full page always asks for the next one (the total header can lag behind fresh rows);
            # a short page ends the read unless the total header says more rows exist.
            total = _int_header(headers, "X-Apify-Pagination-Total")
            if len(page) < page_size and (total is None or offset >= total):
                return

    def get_items(self, dataset_id: str, *, page_size: int = 1000) -> List[Dict[str, Any]]:
        return list(self.iter_items(dataset_id, page_size=page_size))

    # ----- HTTP -------------------------------------------------------------------------------

    def _json(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        body: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        _, _, raw = self._request(method, path, params=params, body=body)
        return _loads(raw, method, path)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        body: Optional[Mapping[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Tuple[int, Any, bytes]:
        # The token travels in the Authorization header, never in the URL, so it cannot leak
        # into error messages, logs or tracebacks that print URLs.
        url = self.api_base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Authorization": "Bearer " + self._token, "Accept": "application/json", "User-Agent": _USER_AGENT}
        if data is not None:
            headers["Content-Type"] = "application/json"
        retry_statuses = _RETRY_GET if method == "GET" else _RETRY_POST
        attempts = 1 + self.max_retries
        for attempt in range(attempts):
            last_attempt = attempt == attempts - 1
            request = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(request, timeout=timeout or self.request_timeout) as response:
                    return response.status, response.headers, response.read()
            except urllib.error.HTTPError as exc:
                raw = _read_quietly(exc)
                if exc.code in retry_statuses and not last_attempt:
                    self._sleep(_backoff(attempt, exc.headers))
                    continue
                raise _api_error(exc.code, raw, method, path, exc.reason) from None
            except (OSError, http.client.HTTPException) as exc:
                # A network failure on a POST is never retried: the run may have started anyway.
                if method == "GET" and not last_attempt:
                    self._sleep(_backoff(attempt, None))
                    continue
                reason = getattr(exc, "reason", None) or exc
                raise ApifyError(f"{method} {path} failed: {reason}") from exc
        raise AssertionError("unreachable")  # pragma: no cover


# ----- helpers ----------------------------------------------------------------------------------


def _as_list(value: StrList) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    return [str(item).strip() for item in value if item is not None and str(item).strip()]


def _int(value: Any, name: str, *, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a whole number, not {value!r}")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number, not {value!r}") from None
    if number != value and not isinstance(value, str):
        raise ValueError(f"{name} must be a whole number, not {value!r}")
    if minimum is not None and number < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    if maximum is not None and number > maximum:
        raise ValueError(f"{name} must be at most {maximum}")
    return number


def _run_params(
    max_total_charge_usd: Optional[float],
    memory_mbytes: Optional[int],
    timeout_secs: Optional[int],
    build: Optional[str],
) -> Dict[str, Any]:
    params: Dict[str, Any] = {}
    if max_total_charge_usd is not None:
        charge = float(max_total_charge_usd)
        if not charge > 0:
            raise ValueError("max_total_charge_usd must be more than 0")
        params["maxTotalChargeUsd"] = charge
    if memory_mbytes is not None:
        params["memory"] = _int(memory_mbytes, "memory_mbytes", minimum=128)
    if timeout_secs is not None:
        params["timeout"] = _int(timeout_secs, "timeout_secs", minimum=1)
    if build:
        params["build"] = str(build)
    return params


def _segment(value: str) -> str:
    if not value or not isinstance(value, str):
        raise ValueError(f"expected an ID, got {value!r}")
    return urllib.parse.quote(value, safe="~")


def _loads(raw: bytes, method: str, path: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ApifyError(f"{method} {path}: the API answered with something that is not JSON") from None


def _read_quietly(exc: urllib.error.HTTPError) -> bytes:
    try:
        return exc.read() or b""
    except Exception:  # the error body is a courtesy; never let reading it mask the HTTP error
        return b""
    finally:
        exc.close()


def _api_error(status: int, raw: bytes, method: str, path: str, reason: Any = None) -> ApifyApiError:
    error_type, message = "http-error", ""
    try:
        error = json.loads(raw.decode("utf-8")).get("error") or {}
        error_type = str(error.get("type") or error_type)
        message = str(error.get("message") or "")
    except (AttributeError, UnicodeDecodeError, ValueError):
        message = " ".join(raw.decode("utf-8", "replace").split())[:300]
    return ApifyApiError(status, error_type, message or str(reason or ""), method, path)


def _backoff(attempt: int, headers: Any) -> float:
    retry_after = headers.get("Retry-After") if headers is not None else None
    if retry_after:
        try:
            return max(0.0, min(60.0, float(retry_after)))
        except ValueError:
            pass
    return float(min(30, 2 ** attempt))


def _int_header(headers: Any, name: str) -> Optional[int]:
    value = headers.get(name) if headers is not None else None
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None
