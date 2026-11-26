"""Small async HTTP/JSON helpers built on urllib; no third-party client required."""

from __future__ import annotations

import asyncio
import json
import math
from threading import Thread
from typing import Any, Mapping
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


async def fetch_json(
    url: str, *, timeout: float = 10, max_bytes: int = 1_048_576,
    headers: Mapping[str, str] | None = None,
) -> Any:
    """GET and decode a JSON response without blocking an async/UI event loop.

    Use inside ``@app.task``. Only HTTP(S) URLs are accepted; HTTP errors, JSON
    errors and timeouts propagate into the task's error state. Responses are
    bounded by max_bytes (1 MiB by default); sockets use the supplied timeout.
    Redirects and TLS verification follow urllib's standard defaults.

    Cancellation stops awaiting the request; urllib's blocking thread may run
    until its I/O timeout. Timeout is per socket operation, not a total deadline.
    No response is written to disk and no third-party packages are imported.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("fetch_json requires an absolute HTTP(S) URL.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive.")
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer.")

    def request() -> Any:
        request_headers = {"Accept": "application/json", "User-Agent": "BlackRainbow/0.1"}
        request_headers.update(headers or {})
        try:
            with urlopen(Request(url, headers=request_headers), timeout=timeout) as response:
                body = response.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise ValueError(f"JSON response exceeds {max_bytes} bytes.")
                return json.loads(body.decode(response.headers.get_content_charset() or "utf-8-sig"))
        except HTTPError as error:
            error.close()
            raise

    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def deliver(value: Any, error: BaseException | None = None) -> None:
        if not future.done():
            if error is not None:
                future.set_exception(error)
            else:
                future.set_result(value)

    def worker() -> None:
        try:
            value, error = request(), None
        except BaseException as caught:
            value, error = None, caught
        try:
            loop.call_soon_threadsafe(deliver, value, error)
        except RuntimeError:
            pass  # The awaiting task was cancelled and its event loop closed.

    # A cancelled urllib call must not keep Python alive via asyncio's default
    # non-daemon executor. The socket is still bounded by the supplied timeout.
    Thread(target=worker, name="black-rainbow-http", daemon=True).start()
    return await future
