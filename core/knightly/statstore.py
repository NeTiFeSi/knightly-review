"""The file that keeps the statistics of each game, so that only the PGN files that changed are read again."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import pgnfiles

log = logging.getLogger(__name__)


def _digest(files: dict[str, pgnfiles.Stamp]) -> str:
    return hashlib.sha256(json.dumps([[key, *stamp[1:]] for key, stamp in files.items()]).encode()).hexdigest()


def _pack(data: Any) -> bytes:
    return zlib.compress(json.dumps(data, separators=(",", ":")).encode(), 1)


def _unpack(data: bytes) -> Any:
    return json.loads(zlib.decompress(data))


class Saved:
    """An SQLite file. All of it can be worked out anew: when the file cannot be used, it is done without."""

    BATCH = 50  # games written at once
    SCHEMA = (
        "CREATE TABLE IF NOT EXISTS version (version TEXT)",
        "CREATE TABLE IF NOT EXISTS games (key TEXT PRIMARY KEY, mtime INTEGER, size INTEGER, data BLOB)",
        "CREATE TABLE IF NOT EXISTS result (files TEXT, data BLOB)",
    )

    def __init__(self, path: Path, version: str, load: Callable[[Any], Any]):
        """`load`: makes the statistics of a game from what `add` was given; it raises for damaged ones."""
        self._load = load
        self._path, self._version = path, version
        self._new: list[tuple[str, int, int, bytes]] = []
        self._db: sqlite3.Connection | None = None
        try:
            self._open()
        except sqlite3.Error as e:
            self._failed(e)

    def _open(self) -> None:
        self._db = sqlite3.connect(self._path, timeout=10)
        with self._db as db:
            for table in self.SCHEMA:
                db.execute(table)
            if db.execute("SELECT version FROM version").fetchall() != [(self._version,)]:
                for table in ("version", "games", "result"):
                    db.execute(f"DELETE FROM {table}")
                db.execute("INSERT INTO version VALUES (?)", (self._version,))

    def _failed(self, why: sqlite3.Error) -> None:
        """Goes on with a new file when this one is damaged, and without any when it is locked or cannot be written."""
        log.warning("the saved statistics cannot be used: %s", why)
        self.close()
        if isinstance(why, sqlite3.OperationalError):
            return
        try:
            for path in (self._path, self._path.with_name(self._path.name + "-journal")):
                path.unlink(missing_ok=True)
            self._open()
        except (OSError, sqlite3.Error) as e:
            log.warning("they cannot be made again: %s", e)
            self.close()

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    def known(self, files: dict[str, pgnfiles.Stamp]) -> set[str]:
        """Those of `files` that did not change. What was kept of files that are gone is dropped."""
        if self._db is None:
            return set()
        try:
            kept = {key: stamp for key, *stamp in self._db.execute("SELECT key, mtime, size FROM games")}
            with self._db as db:
                db.executemany("DELETE FROM games WHERE key = ?", [(key,) for key in kept.keys() - files.keys()])
        except sqlite3.Error as e:
            self._failed(e)
            return set()
        return {key for key, stamp in files.items() if kept.get(key) == list(stamp[1:])}

    def get(self, key: str) -> tuple[bool, Any]:
        """Whether there is something of the game, and what (None: it is nobody's of the accounts)."""
        if self._db is None:
            return False, None
        try:
            row = self._db.execute("SELECT data FROM games WHERE key = ?", (key,)).fetchone()
        except sqlite3.Error as e:
            self._failed(e)
            return False, None
        if row is None:
            return False, None
        try:
            one = _unpack(row[0])
            return True, one and self._load(one)
        except (zlib.error, ValueError, KeyError, TypeError):  # only this one is read again
            log.warning("the saved statistics of %s are damaged", key)
            return False, None

    def add(self, key: str, stamp: pgnfiles.Stamp, one: Any) -> None:
        self._new.append((key, *stamp[1:], _pack(one)))
        if len(self._new) >= self.BATCH:
            self.write()

    def write(self) -> None:
        new, self._new = self._new, []
        if self._db is None or not new:
            return
        try:
            with self._db as db:
                db.executemany("INSERT OR REPLACE INTO games VALUES (?, ?, ?, ?)", new)
        except sqlite3.Error as e:
            self._failed(e)

    def result(self, files: dict[str, pgnfiles.Stamp]) -> dict[str, Any] | None:
        """The statistics of all of `files`, when none was added, changed or removed since."""
        if self._db is None:
            return None
        try:
            row = self._db.execute("SELECT data FROM result WHERE files = ?", (_digest(files),)).fetchone()
            return _unpack(row[0]) if row else None
        except sqlite3.Error as e:
            self._failed(e)
        except (zlib.error, ValueError, TypeError):
            log.warning("the saved result is damaged")
        return None

    def keep(self, files: dict[str, pgnfiles.Stamp], result: dict[str, Any]) -> None:
        if self._db is None:
            return
        try:
            with self._db as db:
                db.execute("DELETE FROM result")
                db.execute("INSERT INTO result VALUES (?, ?)", (_digest(files), _pack(result)))
        except sqlite3.Error as e:
            self._failed(e)
