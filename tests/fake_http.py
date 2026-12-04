"""A scripted stand-in for urllib.request.urlopen: no test in this repo touches the network."""

from __future__ import annotations

import email.message
import io
import json
import urllib.error
import urllib.parse
from typing import Any, Dict, List, Optional
from unittest import mock


def _headers(values: Optional[Dict[str, Any]]) -> email.message.Message:
    message = email.message.Message()
    for key, value in (values or {}).items():
        message[key] = str(value)
    return message


def _body(value: Any) -> bytes:
    if isinstance(value, bytes):
        return value
    return json.dumps(value).encode("utf-8")


class FakeResponse:
    def __init__(self, status: int, body: Any, headers: Optional[Dict[str, Any]] = None) -> None:
        self.status = status
        self.headers = _headers(headers)
        self._body = _body(body)

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        return False


class FakeHTTP:
    """Replays scripted replies in order and records every request it receives.

    A reply is ``(status, body)`` or ``(status, body, headers)``; a status >= 400 raises
    urllib's HTTPError like the real urlopen; an exception instance is raised as is.
    """

    def __init__(self, *replies: Any) -> None:
        self.replies: List[Any] = list(replies)
        self.requests: List[Any] = []
        self.timeouts: List[Optional[float]] = []

    def __call__(self, request: Any, timeout: Optional[float] = None) -> FakeResponse:
        self.requests.append(request)
        self.timeouts.append(timeout)
        if not self.replies:
            raise AssertionError(f"unexpected request: {request.get_method()} {request.full_url}")
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        status, body = reply[0], reply[1]
        headers = reply[2] if len(reply) > 2 else None
        if status >= 400:
            raise urllib.error.HTTPError(request.full_url, status, "error", _headers(headers), io.BytesIO(_body(body)))
        return FakeResponse(status, body, headers)

    def patch(self) -> Any:
        return mock.patch("urllib.request.urlopen", self)

    # helpers for assertions
    def call(self, index: int) -> Dict[str, Any]:
        request = self.requests[index]
        parsed = urllib.parse.urlsplit(request.full_url)
        return {
            "method": request.get_method(),
            "url": request.full_url,
            "path": parsed.path,
            "query": dict(urllib.parse.parse_qsl(parsed.query)),
            "authorization": request.get_header("Authorization"),
            "content_type": request.get_header("Content-type"),
            "json": json.loads(request.data.decode("utf-8")) if request.data else None,
        }


def run_object(run_id: str = "run1", status: str = "SUCCEEDED", dataset_id: str = "ds1", **extra: Any) -> Dict[str, Any]:
    run = {"id": run_id, "status": status, "defaultDatasetId": dataset_id}
    run.update(extra)
    return {"data": run}
