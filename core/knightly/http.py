"""Polite HTTP: one shared session, a project User-Agent, and waiting on HTTP 429."""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from . import USER_AGENT


class Cancelled(Exception):
    pass


class RateLimited(Exception):
    """The site asked us to slow down and retries ran out."""


def session(token: str = "", contact: str = "") -> requests.Session:
    """`contact`: an email address added to the User-Agent, so the site can reach whoever runs this
    (Chess.com's API asks for one)."""
    s = requests.Session()
    s.headers["User-Agent"] = f"{USER_AGENT} contact: {contact}" if contact else USER_AGENT
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
    return s


def sleep(seconds: float, cancel: threading.Event | None) -> None:
    if cancel is None:
        time.sleep(seconds)
    elif cancel.wait(seconds):
        raise Cancelled()


def get(s: requests.Session, url: str, **kw: Any) -> requests.Response:
    """GET as `_request` does it."""
    return _request(s.get, url, **kw)


def post(s: requests.Session, url: str, **kw: Any) -> requests.Response:
    return _request(s.post, url, **kw)


def download(
    s: requests.Session,
    url: str,
    path: Path,
    *,
    sha256: str = "",
    progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
) -> None:
    """Write what is at `url` to `path`, which is there only once it is whole and has the checksum, if one is given.
    `progress(done, total)`: in bytes, `total` 0 when the site doesn't say."""
    tmp = path.with_name(path.name + ".tmp")
    digest = hashlib.sha256()
    try:
        with get(s, url, stream=True, cancel=cancel, timeout=60) as r, open(tmp, "wb") as f:
            r.raise_for_status()
            total, done = int(r.headers.get("Content-Length", 0)), 0
            for chunk in r.iter_content(1 << 16):
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if sha256 and digest.hexdigest() != sha256:
            raise RuntimeError(f"checksum mismatch downloading {path.name}; try again")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _request(
    send: Callable[..., requests.Response],
    url: str,
    *,
    cancel: threading.Event | None = None,
    retries: int = 2,
    wait_429: float = 60.0,
    on_wait: Callable[[float], None] | None = None,
    **kw: Any,
) -> requests.Response:
    """On HTTP 429, waits `wait_429` seconds (or Retry-After), then tries again. `kw` goes to requests."""
    kw.setdefault("timeout", 30)
    for attempt in range(retries + 1):
        r = send(url, **kw)
        if r.status_code != 429:
            return r
        r.close()
        if attempt == retries:
            break
        try:
            wait = float(r.headers.get("Retry-After", wait_429))
        except ValueError:
            wait = wait_429
        if on_wait:
            on_wait(wait)
        sleep(wait, cancel)
    raise RateLimited(url)
