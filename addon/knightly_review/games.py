"""Your games by position, kept in memory between cards."""

from __future__ import annotations

import contextlib
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from . import settings
from .vendor.knightly import database

# (folder, accounts and filters; what it was last brought up to date with; it)
_index: tuple[Any, Any, Any] | None = None
_index_lock = threading.Lock()


def index(opts: Any) -> Any:
    """Only what changed is read; the index is not built again, which takes long."""
    global _index
    cache = settings.CACHE_PATH
    # The cache file also changes with every live analysis; its games only after a fetch.
    # The day: games leave the look-back as time passes.
    stamp = (database.files(opts), _games_stamp(cache), time.strftime("%Y-%m-%d") if opts.history_days > 0 else "")
    owner = (opts.pgn_dir, repr(opts.accounts), opts.history_days, repr(opts.time_classes), opts.rated_only)
    with _index_lock:
        if _index is None or _index[0] != owner:
            _index = (owner, None, database.Index())
        if _index[1] != stamp:
            database.update(_index[2], opts, cache)
            _index = (owner, stamp, _index[2])
        return _index[2]


def _games_stamp(cache: Path) -> tuple:
    if not cache.exists():
        return ()
    with contextlib.closing(sqlite3.connect(cache, timeout=30)) as db:
        return db.execute("SELECT count(*), max(rowid) FROM games").fetchone()
