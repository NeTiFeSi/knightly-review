"""Persistent cache for games, evals, HTTP validators and small state.

SQLite in WAL mode: one file, no server, safe to use from several threads (one
connection per thread) and several processes at once (the add-on and, later, the
companion). `Cache` is the interface; a Valkey/Redis version can implement it for
a hosted deployment.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from .model import Eval, Game


class Candidate(NamedTuple):
    """A move of one of your games worth a puzzle (the candidates table)."""

    game: str  # Game.key
    ply: int
    end_ts: int
    fen_key: str
    mine: bool
    phase: str
    move: str
    loss: float


SCHEMA = """
CREATE TABLE IF NOT EXISTS evals (
  fen_key TEXT PRIMARY KEY,
  effort INTEGER NOT NULL,   -- the Stockfish depth the position was searched to (one line per legal move)
  data TEXT NOT NULL,
  updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS scans (
  fen_key TEXT NOT NULL,
  move TEXT NOT NULL,        -- the UCI move searched on its own; '' = the best line (one line); '*N' = the top N lines
  effort INTEGER NOT NULL,   -- the depth of the scan
  data TEXT NOT NULL,        -- an Eval: one line, or N for '*N'
  updated INTEGER NOT NULL,
  PRIMARY KEY (fen_key, move)
);
CREATE TABLE IF NOT EXISTS game_evals (  -- the annotation's search of a position (engine/stopping.py)
  fen_key TEXT PRIMARY KEY,
  version INTEGER NOT NULL,  -- stopping.VERSION it was searched under; another version is searched again
  data TEXT NOT NULL,        -- {"lines": the 2 best, "moves": {uci: line} of chosen moves, "nodes", "why"}
  updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS tree_evals (  -- a solution tree's probe of a position (engine/analyse.py, Engine.probe)
  fen_key TEXT PRIMARY KEY,
  version INTEGER NOT NULL,  -- stopping.TREE_VERSION it was searched under; another version is searched again
  data TEXT NOT NULL,        -- an Eval (the best lines, up to the first one that is not a good move) + "ask"
  updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS materials (  -- the material engine's value of every legal move (material.py)
  fen_key TEXT PRIMARY KEY,
  version INTEGER NOT NULL,  -- material.VERSION it was computed with; another version is computed again
  data TEXT NOT NULL,        -- {uci: material kept}
  updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS games (
  source TEXT NOT NULL,
  id TEXT NOT NULL,
  user TEXT NOT NULL,
  end_ts INTEGER NOT NULL,
  data TEXT NOT NULL,
  analysis TEXT,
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
CREATE TABLE IF NOT EXISTS annotations (  -- stage 2: the scan of a position, from one side (stages/annotate.py)
  fen_key TEXT NOT NULL,
  ply INTEGER NOT NULL,
  mine INTEGER NOT NULL,     -- 1: the user's moves, 0: the opponents', 2: other players' (in their games)
  depth INTEGER NOT NULL,
  data TEXT NOT NULL,        -- {"best": line, "lines": {move: line}}
  updated INTEGER NOT NULL,
  PRIMARY KEY (fen_key, ply, mine)
);
CREATE TABLE IF NOT EXISTS candidates (   -- stage 3: moves of your games worth a puzzle, for stage 4 (stages/candidates.py)
  game TEXT NOT NULL,        -- the game's key (source:id)
  ply INTEGER NOT NULL,      -- one game, one ply: one position, one move
  end_ts INTEGER NOT NULL,   -- the game's end: newest games are built first
  fen_key TEXT NOT NULL,
  mine INTEGER NOT NULL,     -- 1: your move, 0: your opponent's
  phase TEXT NOT NULL,       -- opening | middlegame | endgame, in that game (the per-phase quotas)
  move TEXT NOT NULL,        -- the move played (UCI)
  loss REAL NOT NULL,        -- what it lost, from the annotation
  status TEXT NOT NULL,      -- pending | made | rejected | skipped | capped (the game had its puzzles)
  updated INTEGER NOT NULL,
  PRIMARY KEY (game, ply)
);
CREATE INDEX IF NOT EXISTS candidates_order ON candidates (status, end_ts, game, loss);
CREATE TABLE IF NOT EXISTS guesses (      -- the study stage: positions of other players' games judged for a card
  key TEXT PRIMARY KEY,      -- the note key (notes.guess_key): player and position
  status TEXT NOT NULL,      -- made | rejected
  updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (       -- notes and suspensions waiting to be written into the collection
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,        -- note | suspend
  data TEXT NOT NULL,
  created INTEGER NOT NULL
);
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


SCHEMA_VERSION = 5  # 2: evals carry WDL; 3: evals per engine; 4: Stockfish only, every move searched together; 5: scans


def fen_key(fen: str) -> str:
    """FEN without the move counters, so transpositions share cache entries."""
    return " ".join(fen.split()[:4])


def _index_players(c: sqlite3.Connection, source: str, gid: str, white: str, black: str) -> None:
    for name, is_white in ((white, 1), (black, 0)):
        if name:
            c.execute(
                "INSERT OR IGNORE INTO game_players (source, id, name, white) VALUES (?,?,?,?)",
                (source, gid, name.lower(), is_white),
            )


class Cache(Protocol):
    def get_eval(self, key: str, min_effort: int = 0) -> Eval | None: ...
    def put_eval(self, key: str, ev: Eval) -> None: ...
    def get_scan(self, key: str, names: Iterable[str], min_effort: int) -> dict[str, Eval]: ...
    def put_scan(self, key: str, found: dict[str, Eval]) -> None: ...
    def get_game_eval(self, key: str, version: int) -> dict | None: ...
    def put_game_eval(self, key: str, version: int, data: dict) -> None: ...
    def get_tree_eval(self, key: str, version: int) -> dict | None: ...
    def put_tree_eval(self, key: str, version: int, data: dict) -> None: ...
    def get_materials(self, key: str, version: int) -> dict[str, int] | None: ...
    def put_materials(self, key: str, version: int, values: dict[str, int]) -> None: ...
    def put_games(self, games: Iterable[Game], user: str = "") -> int: ...
    def games(self, source: str, user: str, since_ts: int = 0) -> list[Game]: ...
    def games_from(self, source: str, since_ts: int = 0) -> list[Game]: ...
    def get_analysis(self, game: Game) -> list[dict | None] | None: ...
    def put_analysis(self, game: Game, analysis: list[dict | None]) -> None: ...
    def get_http(self, url: str) -> tuple[str | None, str | None]: ...
    def put_http(self, url: str, etag: str | None, last_modified: str | None) -> None: ...
    def get(self, key: str, default: Any = None) -> Any: ...
    def set(self, key: str, value: Any) -> None: ...
    def claim(self, key: str, owner: str, seconds: float) -> bool: ...
    def annotations(self) -> dict[tuple[str, int, int], tuple[int, dict]]: ...
    def put_annotation(self, fen_key: str, ply: int, mine: bool, depth: int, data: dict) -> None: ...
    def add_candidates(self, rows: Iterable[Candidate]) -> int: ...
    def candidates(self, status: str = "pending") -> list[Candidate]: ...
    def set_candidate(self, game: str, ply: int, status: str) -> None: ...
    def uncap_candidates(self) -> None: ...
    def clear_candidates(self) -> None: ...
    def clear_pending_candidates(self) -> None: ...
    def guesses(self) -> dict[str, str]: ...
    def set_guess(self, key: str, status: str) -> None: ...
    def clear_guesses(self) -> None: ...
    def outbox_put(self, kind: str, data: Any) -> int: ...
    def outbox(self) -> list[tuple[int, str, Any]]: ...
    def outbox_done(self, seqs: Iterable[int], notes: dict[str, str] | None = None) -> None: ...
    def published_notes(self) -> dict[str, str] | None: ...
    def publish_notes(self, notes: dict[str, str]) -> None: ...
    def unclaim(self, key: str, owner: str) -> None: ...


NOTES_KEY = "collection_notes"  # kv: the collection's notes, published by the add-on


class SqliteCache:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            row = c.execute("SELECT value FROM kv WHERE key='schema'").fetchone()
            old = not row or int(row[0]) < SCHEMA_VERSION
            cols = {r[1] for r in c.execute("PRAGMA table_info(candidates)")}
            if cols and "game" not in cols:  # candidates by position, before they were by game: judged again
                c.execute("DROP TABLE candidates")
                c.execute("DROP INDEX IF EXISTS candidates_order")
            if old:
                c.execute("DROP TABLE IF EXISTS evals")
                c.execute("DROP TABLE IF EXISTS scans")
            c.executescript(SCHEMA)
            if old:
                c.execute("UPDATE games SET analysis=NULL")
                c.execute("DELETE FROM kv WHERE key LIKE 'cloudmiss:%'")
                c.execute("INSERT OR REPLACE INTO kv (key, value) VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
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

    # evals
    def get_eval(self, key: str, min_effort: int = 0) -> Eval | None:
        """The position's search, if it went at least to depth `min_effort`."""
        row = self._conn().execute("SELECT data FROM evals WHERE fen_key=? AND effort>=?", (key, min_effort)).fetchone()
        return Eval.from_json(json.loads(row[0])) if row else None

    def put_eval(self, key: str, ev: Eval) -> None:
        """Save the position's search under the depth it REACHED (`ev.depth`, the shallowest of its lines), never
        the depth asked for: a search cut short (time cap, stop) must not answer a later request for the full depth.
        There is deliberately no way to pass another depth."""
        effort = ev.depth
        with self._conn() as c:
            c.execute(
                """INSERT INTO evals (fen_key, effort, data, updated) VALUES (?,?,?,?)
                   ON CONFLICT (fen_key) DO UPDATE SET
                     effort=excluded.effort, data=excluded.data, updated=excluded.updated
                   WHERE excluded.effort >= evals.effort""",
                (key, effort, json.dumps(ev.to_json()), int(time.time())),
            )

    # scans: the cheap first look at a position (see engine/analyse.py)
    def get_scan(self, key: str, names: Iterable[str], min_effort: int) -> dict[str, Eval]:
        """The saved scans called `names` (a UCI move, '' for the best line, '*N' for the top N lines), those
        searched at least to `min_effort`."""
        want = list(names)
        if not want:
            return {}
        rows = self._conn().execute(
            f"SELECT move, data FROM scans WHERE fen_key=? AND effort>=? AND move IN ({','.join('?' * len(want))})",
            (key, min_effort, *want),
        )
        return {m: Eval.from_json(json.loads(d)) for m, d in rows}

    def put_scan(self, key: str, found: dict[str, Eval]) -> None:
        """Save each scan under the depth it reached (its `ev.depth`), as `put_eval`."""
        with self._conn() as c:
            for move, ev in found.items():
                effort = ev.depth
                c.execute(
                    """INSERT INTO scans (fen_key, move, effort, data, updated) VALUES (?,?,?,?,?)
                       ON CONFLICT (fen_key, move) DO UPDATE SET
                         effort=excluded.effort, data=excluded.data, updated=excluded.updated
                       WHERE excluded.effort >= scans.effort""",
                    (key, move, effort, json.dumps(ev.to_json()), int(time.time())),
                )

    # game evals: the annotation's search of each position (engine/stopping.py), searched again on a new version
    def get_game_eval(self, key: str, version: int) -> dict | None:
        row = (
            self._conn().execute("SELECT data FROM game_evals WHERE fen_key=? AND version=?", (key, version)).fetchone()
        )
        return json.loads(row[0]) if row else None

    def put_game_eval(self, key: str, version: int, data: dict) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO game_evals (fen_key, version, data, updated) VALUES (?,?,?,?)",
                (key, version, json.dumps(data), int(time.time())),
            )

    # tree evals: a solution tree's probe of each position (engine/analyse.py), searched again on a new version
    def get_tree_eval(self, key: str, version: int) -> dict | None:
        row = (
            self._conn().execute("SELECT data FROM tree_evals WHERE fen_key=? AND version=?", (key, version)).fetchone()
        )
        return json.loads(row[0]) if row else None

    def put_tree_eval(self, key: str, version: int, data: dict) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO tree_evals (fen_key, version, data, updated) VALUES (?,?,?,?)",
                (key, version, json.dumps(data), int(time.time())),
            )

    # materials: the material engine's values (material.py), computed again when its version changes
    def get_materials(self, key: str, version: int) -> dict[str, int] | None:
        row = (
            self._conn().execute("SELECT data FROM materials WHERE fen_key=? AND version=?", (key, version)).fetchone()
        )
        return json.loads(row[0]) if row else None

    def put_materials(self, key: str, version: int, values: dict[str, int]) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO materials (fen_key, version, data, updated) VALUES (?,?,?,?)",
                (key, version, json.dumps(values), int(time.time())),
            )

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

    def get_analysis(self, game: Game) -> list[dict | None] | None:
        row = (
            self._conn()
            .execute("SELECT analysis FROM games WHERE source=? AND id=?", (game.source, game.id))
            .fetchone()
        )
        return json.loads(row[0]) if row and row[0] else None

    def put_analysis(self, game: Game, analysis: list[dict | None]) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE games SET analysis=? WHERE source=? AND id=?",
                (json.dumps(analysis), game.source, game.id),
            )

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

    # leases: one owner at a time across threads and processes (engine/broker.py)
    def claim(self, key: str, owner: str, seconds: float) -> bool:
        """Hold `key` for `seconds` if it is free, expired or held by `owner` already (renewed). One statement,
        so two processes can't both win."""
        now = time.time()
        value = json.dumps({"owner": owner, "until": now + seconds})
        with self._conn() as c:
            cur = c.execute(
                """INSERT INTO kv (key, value) VALUES (?,?) ON CONFLICT (key) DO UPDATE SET value=excluded.value
                   WHERE json_extract(kv.value, '$.owner')=? OR json_extract(kv.value, '$.until')<?""",
                (key, value, owner, now),
            )
            return cur.rowcount > 0

    def unclaim(self, key: str, owner: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM kv WHERE key=? AND json_extract(value, '$.owner')=?", (key, owner))

    # stage tables (see the stages)
    def annotations(self) -> dict[tuple[str, int, int], tuple[int, dict]]:
        """Every annotated position: (fen key, ply, side) → (scan depth, data). Side: 1 (or True) your moves, 0 (or
        False) your opponents', 2 other players' (stages/annotate.THEIRS)."""
        rows = self._conn().execute("SELECT fen_key, ply, mine, depth, data FROM annotations").fetchall()
        return {(k, ply, mine): (depth, json.loads(d)) for k, ply, mine, depth, d in rows}

    def put_annotation(self, fen_key: str, ply: int, mine: int, depth: int, data: dict) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO annotations (fen_key, ply, mine, depth, data, updated) VALUES (?,?,?,?,?,?)",
                (fen_key, ply, int(mine), depth, json.dumps(data), int(time.time())),
            )

    def add_candidates(self, rows: Iterable[Candidate]) -> int:
        """Pending candidates, from positions not on a card. One already listed is pending again when it made a
        puzzle, was skipped or capped (the note never reached the collection, or was deleted from it: it is made
        again), or when its move or loss changed."""
        n = 0
        with self._conn() as c:
            for r in rows:
                cur = c.execute(
                    """INSERT INTO candidates (game, ply, end_ts, fen_key, mine, phase, move, loss, status, updated)
                       VALUES (?,?,?,?,?,?,?,?,'pending',?)
                       ON CONFLICT (game, ply) DO UPDATE SET
                         end_ts=excluded.end_ts, fen_key=excluded.fen_key, mine=excluded.mine, phase=excluded.phase,
                         move=excluded.move, loss=excluded.loss, status='pending', updated=excluded.updated
                       WHERE candidates.status IN ('made', 'skipped', 'capped')
                         OR candidates.move != excluded.move OR candidates.loss != excluded.loss""",
                    (r.game, r.ply, r.end_ts, r.fen_key, int(r.mine), r.phase, r.move, r.loss, int(time.time())),
                )
                n += cur.rowcount
        return n

    def candidates(self, status: str = "pending") -> list[Candidate]:
        """Candidates in the order they are built: game by game, newest first; in a game, biggest loss first."""
        rows = (
            self._conn()
            .execute(
                """SELECT game, ply, end_ts, fen_key, mine, phase, move, loss FROM candidates WHERE status=?
                   ORDER BY end_ts DESC, game, loss DESC, ply""",
                (status,),
            )
            .fetchall()
        )
        return [Candidate(g, ply, ts, k, bool(mine), ph, mv, loss) for g, ply, ts, k, mine, ph, mv, loss in rows]

    def set_candidate(self, game: str, ply: int, status: str) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE candidates SET status=?, updated=? WHERE game=? AND ply=?",
                (status, int(time.time()), game, ply),
            )

    def uncap_candidates(self) -> None:
        """The capped candidates are pending again: their games' quotas are judged anew (a puzzle left the
        collection, or the limits changed)."""
        with self._conn() as c:
            c.execute("UPDATE candidates SET status='pending' WHERE status='capped'")

    def clear_candidates(self) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM candidates")

    def clear_pending_candidates(self) -> None:
        """Forget the candidates not judged yet (their thresholds changed); made and rejected ones stay."""
        with self._conn() as c:
            c.execute("DELETE FROM candidates WHERE status='pending'")

    def guesses(self) -> dict[str, str]:
        """Guess-the-move positions judged already: note key → made | rejected."""
        return dict(self._conn().execute("SELECT key, status FROM guesses").fetchall())

    def set_guess(self, key: str, status: str) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO guesses (key, status, updated) VALUES (?,?,?)", (key, status, int(time.time()))
            )

    def clear_guesses(self) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM guesses")

    def outbox_put(self, kind: str, data: Any) -> int:
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO outbox (kind, data, created) VALUES (?,?,?)", (kind, json.dumps(data), int(time.time()))
            )
            return int(cur.lastrowid or 0)

    def outbox(self) -> list[tuple[int, str, Any]]:
        """What waits to be written into the collection, oldest first."""
        rows = self._conn().execute("SELECT seq, kind, data FROM outbox ORDER BY seq").fetchall()
        return [(seq, kind, json.loads(d)) for seq, kind, d in rows]

    def outbox_done(self, seqs: Iterable[int], notes: dict[str, str] | None = None) -> None:
        """These items are in the collection now; `notes`: the collection's notes with them, published in the same
        transaction (so a reader never sees a note in neither)."""
        with self._conn() as c:
            c.executemany("DELETE FROM outbox WHERE seq=?", [(s,) for s in seqs])
            if notes is not None:
                c.execute(
                    "INSERT OR REPLACE INTO kv (key, value) VALUES (?,?)",
                    (NOTES_KEY, json.dumps({"ts": time.time(), "notes": notes})),
                )

    def published_notes(self) -> dict[str, str] | None:
        """The collection's notes (key → PGN) as the add-on last published them; None: never published."""
        got = self.get(NOTES_KEY)
        return got["notes"] if got else None

    def publish_notes(self, notes: dict[str, str]) -> None:
        """For processes without the collection (the daemon): its notes, key → PGN."""
        self.set(NOTES_KEY, {"ts": time.time(), "notes": notes})
