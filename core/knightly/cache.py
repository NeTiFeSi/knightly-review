"""Persistent cache for downloaded games, HTTP validators and small state.

SQLite in WAL mode: one file, no server, safe to use from several threads (one connection per thread) and several
processes at once (the add-on and the command line). `Cache` is the interface.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol

from .model import Game

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
  source TEXT NOT NULL,
  id TEXT NOT NULL,
  user TEXT NOT NULL,
  end_ts INTEGER NOT NULL,
  data TEXT NOT NULL,
  PRIMARY KEY (source, id)
);
CREATE INDEX IF NOT EXISTS games_user ON games (source, user, end_ts);
CREATE TABLE IF NOT EXISTS game_players (
  source TEXT NOT NULL,
  id TEXT NOT NULL,
  name TEXT NOT NULL,        -- lowercase, as the game names the player
  white INTEGER NOT NULL,    -- 1: played White
  PRIMARY KEY (source, id, white)
);
CREATE INDEX IF NOT EXISTS game_players_name ON game_players (name, source);
CREATE TABLE IF NOT EXISTS http (
  url TEXT PRIMARY KEY,
  etag TEXT,
  last_modified TEXT,
  fetched INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


def _index_players(c: sqlite3.Connection, source: str, gid: str, white: str, black: str) -> None:
    for name, is_white in ((white, 1), (black, 0)):
        if name:
            c.execute(
                "INSERT OR IGNORE INTO game_players (source, id, name, white) VALUES (?,?,?,?)",
                (source, gid, name.lower(), is_white),
            )


class Cache(Protocol):
    def put_games(self, games: Iterable[Game], user: str = "") -> int: ...
    def games(self, source: str, user: str, since_ts: int = 0) -> list[Game]: ...
    def games_from(self, source: str, since_ts: int = 0) -> list[Game]: ...
    def get_http(self, url: str) -> tuple[str | None, str | None]: ...
    def put_http(self, url: str, etag: str | None, last_modified: str | None) -> None: ...
    def get(self, key: str, default: Any = None) -> Any: ...
    def set(self, key: str, value: Any) -> None: ...


class SqliteCache:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        with self._conn() as c:
            c.executescript(SCHEMA)
            if not c.execute("SELECT 1 FROM kv WHERE key='players_indexed'").fetchone():
                # Caches from before game_players: index the players of the games already stored.
                for source, gid, data in c.execute("SELECT source, id, data FROM games").fetchall():
                    d = json.loads(data)
                    _index_players(c, source, gid, d.get("white", ""), d.get("black", ""))
                c.execute("INSERT OR REPLACE INTO kv (key, value) VALUES ('players_indexed', '1')")

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.conn = c
        return c

    def close(self) -> None:
        c = getattr(self._local, "conn", None)
        if c is not None:
            c.close()
            self._local.conn = None

    # games
    def put_games(self, games: Iterable[Game], user: str = "") -> int:
        """Store new games (one already stored is left as it is, but gets the clock times it lacked). `user`: the
        account they were fetched for; `games` finds each game by either player's name anyway. Returns how many
        are new."""
        n = 0
        with self._conn() as c:
            for g in games:
                data = json.dumps(g.to_json())
                cur = c.execute(
                    "INSERT OR IGNORE INTO games (source, id, user, end_ts, data) VALUES (?,?,?,?,?)",
                    (g.source, g.id, user.lower(), g.end_ts, data),
                )
                n += cur.rowcount
                if not cur.rowcount and g.clocks:
                    c.execute(
                        "UPDATE games SET data=? WHERE source=? AND id=?"
                        " AND coalesce(json_array_length(json_extract(data, '$.clocks')), 0) = 0",
                        (data, g.source, g.id),
                    )
                _index_players(c, g.source, g.id, g.white, g.black)
        return n

    def games(self, source: str, user: str, since_ts: int = 0) -> list[Game]:
        """The games of `source` that `user` played (either colour), newest first."""
        rows = (
            self._conn()
            .execute(
                """SELECT g.data FROM games g JOIN game_players p ON p.source = g.source AND p.id = g.id
                   WHERE p.name=? AND g.source=? AND g.end_ts>=? ORDER BY g.end_ts DESC""",
                (user.lower(), source, since_ts),
            )
            .fetchall()
        )
        return [Game.from_json(json.loads(r[0])) for r in rows]

    def games_from(self, source: str, since_ts: int = 0) -> list[Game]:
        """Every game of `source`, newest first."""
        rows = (
            self._conn()
            .execute("SELECT data FROM games WHERE source=? AND end_ts>=? ORDER BY end_ts DESC", (source, since_ts))
            .fetchall()
        )
        return [Game.from_json(json.loads(r[0])) for r in rows]

    # HTTP validators
    def get_http(self, url: str) -> tuple[str | None, str | None]:
        row = self._conn().execute("SELECT etag, last_modified FROM http WHERE url=?", (url,)).fetchone()
        return (row[0], row[1]) if row else (None, None)

    def put_http(self, url: str, etag: str | None, last_modified: str | None) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO http (url, etag, last_modified, fetched) VALUES (?,?,?,?)",
                (url, etag, last_modified, int(time.time())),
            )

    # small JSON state (sync cursors, cooldowns)
    def get(self, key: str, default: Any = None) -> Any:
        row = self._conn().execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key: str, value: Any) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?,?)", (key, json.dumps(value)))
