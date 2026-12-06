"""Engine checks with the project's own definitions: what the MCP server (mcp_server.py) answers, as plain functions.

- `analyse`: a position's best lines, with the win rate (WDL) each keeps, as the product judges them.
- `grade`: every legal move graded by `select.grade_position` (win-rate loss, NAG, accepted or not).
- `card`: a note's cards as the collection has them (root, candidates, NAGs, tree size), and optionally the same
  root graded again at a chosen depth, with the differences.

One Stockfish pool is kept warm across calls, searches go through the cache like the add-on's, and every call holds
the machine-wide Stockfish lock (locks.py): when another process (the add-on) is searching, a call waits up to
`wait` seconds, then says who is busy instead of hanging.

By default the add-on's cache is only read (`Overlay`): what the checks compute goes into a cache of their own.
"""

from __future__ import annotations

import io
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import chess
import chess.pgn

from . import locks
from .cache import SCHEMA_VERSION, SqliteCache, fen_key
from .config import Config
from .engine.analyse import FULL_SEARCH_SECONDS, Analyser
from .engine.broker import INTERACTIVE, Pool
from .http import Cancelled
from .model import Eval, Line
from .notes import KR_TAG
from .select import ACCEPTED, NAG_SYMBOL, grade_eval

DEFAULT_THREADS = 2  # Stockfish threads of the checks: few, so the add-on keeps the CPU
DEFAULT_WAIT = 60.0  # seconds a call waits for another process's search before saying the engine is busy
NOTE_KIND = "note"  # outbox items that are notes (supervisor.NOTE)
NOTES_WHERE = "published by the add-on or waiting in its outbox"
MEMO_SIZE = 512  # answers of `analyse` kept in memory


def schema_of(path: str | Path) -> int | None:
    """The schema version of a cache file, read without opening it for writing (None: no file, or no version)."""
    if not Path(path).is_file():
        return None
    try:
        db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    except sqlite3.Error:
        return None
    try:
        return _stored_schema(db)
    except sqlite3.DatabaseError as e:
        if _no_schema(e):  # no kv table, or not a database at all
            return None
        raise  # locked and the like: the caller says it, to retry
    finally:
        db.close()


def _no_schema(e: sqlite3.DatabaseError) -> bool:
    return "no such table" in str(e) or "not a database" in str(e)


def _stored_schema(db: sqlite3.Connection) -> int | None:
    row = db.execute("SELECT value FROM kv WHERE key='schema'").fetchone()
    return int(row[0]) if row else None


class Busy(RuntimeError):
    """Another process is using Stockfish (the add-on, most likely)."""


class Unusable(LookupError):
    """A shared cache that can't answer: not made yet, or at another schema than this core's."""


class ReadOnlyCache(SqliteCache):
    """A cache file opened read-only: never created, migrated or written (SQLite refuses every write). Opened at
    the first read, and only at this core's schema (`SCHEMA_VERSION`): a cache the add-on hasn't made yet, or made
    by another version, raises `Unusable` (checked again at the next read, so an updated add-on is picked up)."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        self._local = threading.local()

    def _conn(self) -> sqlite3.Connection:
        """The connection, after checking the schema at every read (one indexed row): the add-on can migrate its
        cache while the server runs."""
        c = getattr(self._local, "conn", None)
        if c is None:
            if not Path(self.path).is_file():
                raise Unusable(f"no cache at {self.path}")
            try:
                c = sqlite3.connect(f"{Path(self.path).resolve().as_uri()}?mode=ro", uri=True, timeout=30)
                c.execute("PRAGMA busy_timeout=30000")
            except sqlite3.Error as e:
                raise Unusable(f"{self.path}: {e}") from None
            self._local.conn = c
        try:
            found = _stored_schema(c)
        except sqlite3.DatabaseError as e:  # "database is locked" and the like are said to the caller, to retry
            if not _no_schema(e):
                raise
            found = None
        if found != SCHEMA_VERSION:
            self.close()
            raise Unusable(f"{self.path} is at schema {found}, not {SCHEMA_VERSION}")
        return c


class SchemaGuard(SqliteCache):
    """The add-on's cache for `--write-cache`: opened without migrating it, and used only while it stays at this
    core's schema (checked at every use: the add-on can migrate it while the server runs; then `Unusable`)."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        self._local = threading.local()

    def _conn(self) -> sqlite3.Connection:
        c = super()._conn()
        found = _stored_schema(c)
        if found != SCHEMA_VERSION:
            self.close()
            raise Unusable(f"{self.path} is now at schema {found}, not {SCHEMA_VERSION}: restart without it")
        return c


def _absent(e: Exception) -> bool:
    """A shared cache that has no answer rather than a broken one: not made yet, or at another schema."""
    return isinstance(e, Unusable) or (isinstance(e, sqlite3.OperationalError) and "no such table" in str(e))


class Overlay:
    """Reads from `own` first, then from `shared` (read-only); every write goes to `own`. The checks' cache over the
    add-on's: they reuse its searches without ever writing into it. A shared cache that is missing, or older and
    without a table, answers nothing."""

    _READS = ("get_eval", "get_game_eval", "get_tree_eval", "get_materials")

    def __init__(self, own: SqliteCache, shared: SqliteCache):
        self.own, self.shared = own, shared
        self.path = own.path

    def _theirs(self, name: str, *a, empty: Any = None, **kw) -> Any:
        try:
            return getattr(self.shared, name)(*a, **kw)
        except (Unusable, sqlite3.OperationalError) as e:
            if _absent(e):
                return empty
            raise

    def __getattr__(self, name: str) -> Any:
        if name in self._READS:
            mine = getattr(self.own, name)
            return lambda *a, **kw: _first(mine(*a, **kw), lambda: self._theirs(name, *a, **kw))
        return getattr(self.own, name)

    def get_scan(self, key: str, names: Iterable[str], min_effort: int) -> dict[str, Eval]:
        names = list(names)
        theirs = self._theirs("get_scan", key, names, min_effort, empty={})
        return {**theirs, **self.own.get_scan(key, names, min_effort)}

    def get(self, key: str, default: Any = None) -> Any:
        got = self.own.get(key)
        return got if got is not None else self._theirs("get", key, default, empty=default)

    def published_notes(self) -> dict[str, str] | None:
        return self._theirs("published_notes")

    def outbox(self) -> list[tuple[int, str, Any]]:
        return self._theirs("outbox", empty=[])

    def close(self) -> None:
        self.own.close()
        self.shared.close()


def _first(found: Any, otherwise: Callable[[], Any]) -> Any:
    return found if found is not None else otherwise()


# ---------------------------------------------------------------- answers


def _board(fen: str) -> chess.Board:
    try:
        board = chess.Board(fen.strip())
    except ValueError as e:
        raise ValueError(f"not a FEN: {fen!r} ({e})") from None
    status = board.status()
    if status != chess.STATUS_VALID:
        raise ValueError(f"not a legal position: {fen!r} ({status!r})")
    return board


def _san_line(board: chess.Board, moves: list[str]) -> list[str]:
    b, out = board.copy(stack=False), []
    for u in moves:
        m = chess.Move.from_uci(u)
        if m not in b.legal_moves:
            break
        out.append(b.san(m))
        b.push(m)
    return out


def _line(board: chess.Board, line: Line) -> dict[str, Any]:
    """One line as the checks show it: the side to move's win rate and WDL, the eval as a PGN shows it (White's
    view), the PV in SAN."""
    white = board.turn == chess.WHITE
    wdl = None
    if line.score.wdl is not None:
        w, d, l = line.score.wdl
        wdl = [w, d, l] if white else [l, d, w]
    out: dict[str, Any] = {
        "move": _san_line(board, line.moves[:1])[0] if line.moves else None,
        "uci": line.moves[0] if line.moves else None,
        "win": round(line.score.win_pct(white), 2) if line.score.wdl else None,
        "wdl": wdl,
        "eval": line.score.pgn(),
        "pv": _san_line(board, line.moves),
    }
    if line.depth is not None:
        out["depth"] = line.depth
    return out


def _over(board: chess.Board) -> dict[str, Any]:
    outcome = board.outcome(claim_draw=False)
    return {"fen": board.fen(), "over": outcome.termination.name.lower() if outcome else "over", "lines": []}


@dataclass
class Card:
    """One card of a note: the position before the `[%kr N]` move, and its candidate moves."""

    number: int
    fen: str
    candidates: list[dict[str, Any]]

    def to_json(self) -> dict[str, Any]:
        return {
            "card": self.number,
            "fen": self.fen,
            "candidates": self.candidates,
            "accepted": [c["move"] for c in self.candidates if c["accepted"]],
            "tree_nodes": sum(c["tree_nodes"] for c in self.candidates),
        }


def _size(node: chess.pgn.GameNode) -> int:
    return 1 + sum(_size(v) for v in node.variations)


def cards_of(pgn: str) -> list[Card]:
    """The cards of a note's PGN (card/README.md, "PGN contract"): each mainline move tagged `[%kr N]` is card N; the
    candidates are that move and its sibling variations, with their NAGs. `tree_nodes` of a candidate: the moves
    of its solution tree below it (the played move's own line is the game, not a tree: 0)."""
    f, out = io.StringIO(pgn), []
    while (game := chess.pgn.read_game(f)) is not None:  # a note can hold several games (notes.card_ids)
        out += _cards_of_game(game)
    return out


def _leads_to_a_card(node: chess.pgn.GameNode) -> bool:
    """Whether a later move of `node`'s main line is a card (`[%kr N]`)."""
    return any(KR_TAG.search(n.comment) for n in node.mainline())


def _cards_of_game(game: chess.pgn.Game) -> list[Card]:
    """The first card's main-line move is the game's (the mistake); what follows it is the next card, not a tree.
    A later card's main-line move is the punishment's best answer, with its solution tree below it (notes.py)."""
    out: list[Card] = []
    node: chess.pgn.GameNode | None = game
    while node is not None and node.variations:
        played = node.variations[0]
        tag = KR_TAG.search(played.comment)
        if tag:
            first = not out
            board = node.board()
            cands = []
            for v in node.variations:
                nag = next((n for n in v.nags if n in NAG_SYMBOL), 0)
                cands.append(
                    {
                        "move": board.san(v.move),
                        "uci": v.move.uci(),
                        "nag": nag,
                        "symbol": NAG_SYMBOL.get(nag, ""),
                        "accepted": nag in ACCEPTED,
                        "main_line": v is played,
                        "played": first and v is played,  # the game's move
                        "tree_nodes": 0 if v is played and _leads_to_a_card(v) else _size(v) - 1,
                    }
                )
            out.append(Card(int(tag[1]), board.fen(), cands))
        node = played
    return out


class Checker:
    """The checks over one cache and one warm Stockfish pool. Not thread-safe: the server calls it from one thread."""

    def __init__(
        self,
        cfg: Config,
        cache,
        *,
        pool: Pool | None = None,
        wait: float = DEFAULT_WAIT,
        analyser_factory: Callable[[Config], Any] | None = None,
    ):
        """`cache`: a SqliteCache, or an `Overlay` over the add-on's; `pool`: the Stockfish processes (default: one
        process, no lease: the machine-wide lock is what keeps the checks and the add-on apart); `analyser_factory`
        (tests): an analyser for a config, instead of the real one over the pool."""
        self.cfg, self.cache, self.wait = cfg, cache, wait
        self.writes_shared = isinstance(cache, SchemaGuard)  # searches go into the add-on's cache too
        self.pool = pool if pool is not None else Pool(cfg)
        self.cancel = threading.Event()  # set by `close`: a search in progress stops
        self._factory = analyser_factory or (
            lambda c: Analyser(
                c, self.cache, self.cancel, pool=self.pool, priority=INTERACTIVE, scan_priority=INTERACTIVE
            )
        )
        self._memo: OrderedDict[tuple, dict[str, Any]] = OrderedDict()
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="knightly-checks")
        self._closed = False
        self._running: object | None = None  # the token of the call running now
        self._interrupted: set[object] = set()  # calls interrupted between starting and saying so
        self._waits: set[threading.Event] = set()  # lock waits in progress (`_engine`), stopped by `interrupt`
        self._guard = threading.RLock()  # reentrant: cancelling a future runs `_forget` at once

    def submit(self, fn: Callable[..., Any], *args: Any) -> Future:
        """Run `fn(*args)` on the checks' one worker thread (one engine, one search at a time)."""
        token = object()  # this call, as `interrupt` tells it apart

        def call() -> Any:
            with self._guard:
                if self._closed or token in self._interrupted:
                    self._interrupted.discard(token)
                    raise Cancelled()
                self.cancel.clear()
                self._running = token
            try:
                return fn(*args)
            finally:
                with self._guard:
                    self._running = None

        fut = self._worker.submit(call)
        fut.knightly_call = token  # type: ignore[attr-defined]
        fut.add_done_callback(lambda _: self._forget(token))
        return fut

    def _forget(self, token: object) -> None:
        with self._guard:
            self._interrupted.discard(token)

    def interrupt(self, fut: Future | None = None) -> None:
        """Stop the call running now (only if it is `fut`, when given): its search, or its wait for the lock."""
        with self._guard:
            token = getattr(fut, "knightly_call", None)
            if fut is not None and self._running is not token:
                if not fut.cancel() and not fut.done():  # started, not running its search yet
                    self._interrupted.add(token)  # forgotten when it is done (`_forget`)
                return
            self.cancel.set()
            for ev in self._waits:
                ev.set()

    def close(self) -> None:
        """Stop a search in progress, wait for the worker, then close the engine and the cache (on the worker's
        thread too: each thread has its own SQLite connection)."""
        with self._guard:
            self._closed = True
        self.interrupt()
        self._worker.submit(self.cache.close)
        self._worker.shutdown(wait=True)
        self.pool.close()
        self.cache.close()

    def _cfg(self, depth: int | None) -> Config:
        if depth is None:
            return self.cfg
        if not 1 <= depth <= 60:
            raise ValueError("depth must be between 1 and 60")
        return replace(self.cfg, annotate=replace(self.cfg.annotate, sf_depth=depth))

    @contextmanager
    def _engine(self) -> Iterator[None]:
        """Hold the machine-wide Stockfish lock for the call (the searches inside take it again for free), waiting
        at most `wait` seconds for another process's search."""
        cancel = threading.Event()
        holder: dict = {}
        timer: threading.Timer | None = None
        timed_out = threading.Event()

        def expire() -> None:
            timed_out.set()
            cancel.set()

        def waiting(h: dict) -> None:
            nonlocal timer
            holder.update(h)
            timer = threading.Timer(self.wait, expire)
            timer.daemon = True
            timer.start()

        stack = ExitStack()
        with self._guard:
            if self.cancel.is_set():
                raise Cancelled()
            self._waits.add(cancel)
        try:
            stack.enter_context(locks.hold(locks.STOCKFISH, cancel, poll=0.2, on_wait=waiting))
        except Cancelled:
            if not timed_out.is_set():
                raise  # interrupted, or the server is closing
            who = f"process {holder.get('pid', '?')} ({holder.get('command') or holder.get('cwd') or '?'})"
            raise Busy(
                f"Stockfish is busy: {who} has been searching for more than {self.wait:.0f} s. Cached answers still "
                "work; try again when it is done."
            ) from None
        finally:
            if timer is not None:
                timer.cancel()
            with self._guard:
                self._waits.discard(cancel)
        with stack:
            yield

    # ------------------------------------------------------------ the tools

    def analyse(self, fen: str, depth: int | None = None, nodes: int | None = None, multipv: int = 1) -> dict[str, Any]:
        """The `multipv` best lines of `fen`, searched to `depth` (default: the full search's) or `nodes`. A depth
        search the cache has (a full search at least that deep) answers for free; a repeated call is answered
        from memory."""
        board = _board(fen)
        if nodes is not None and nodes < 1:
            raise ValueError("nodes must be positive")
        if multipv < 1:
            raise ValueError("multipv must be positive")
        if depth is None and nodes is None:
            depth = self.cfg.annotate.sf_depth
        self._cfg(depth)  # checks the range
        if board.is_game_over():
            return _over(board)
        legal = board.legal_moves.count()
        n = max(1, min(multipv, legal))
        memo_key = ("analyse", fen_key(board.fen()), depth, nodes, n)
        if memo_key in self._memo:
            self._memo.move_to_end(memo_key)
            return {**self._memo[memo_key], "fen": board.fen(), "from": "memory"}
        source, capped = "cache", False
        ev = self.cache.get_eval(fen_key(board.fen()), min_effort=depth) if nodes is None and depth else None
        if not (ev and len(ev.lines) >= n):
            source = "stockfish"
            with self._engine(), self._factory(self.cfg) as an:
                t0 = time.monotonic()
                ev = an.sf.lines(board, n, depth=depth, nodes=nodes)
                capped = time.monotonic() - t0 >= FULL_SEARCH_SECONDS - 1  # stopped by the time cap
                if len(ev.lines) == legal and nodes is None:  # a whole full search: the grade can use it
                    self.cache.put_eval(fen_key(board.fen()), Eval(ev.depth, ev.lines, "stockfish"))
        out = {
            "fen": board.fen(),
            "turn": "white" if board.turn else "black",
            "depth": ev.depth,
            "lines": [_line(board, l) for l in ev.lines[:n]],
            "from": source,
        }
        if not capped and len(ev.lines) >= n and (depth is None or ev.depth >= depth):  # not cut short
            self._remember(memo_key, out)
        return out

    def _remember(self, key: tuple, answer: dict[str, Any]) -> None:
        self._memo[key] = answer
        while len(self._memo) > MEMO_SIZE:
            self._memo.popitem(last=False)

    def grade(self, fen: str, depth: int | None = None) -> dict[str, Any]:
        """Every legal move of `fen` graded as a puzzle position's moves are (`select.grade_position`, the full
        search at `depth`, default the settings' `sf_depth`): its win-rate loss against the best move, its NAG,
        and whether a card accepts it by default. Best first."""
        board = _board(fen)
        cfg = self._cfg(depth)
        if board.is_game_over():
            return _over(board)
        asked = cfg.annotate.sf_depth
        memo_key = ("grade", fen_key(board.fen()), asked)
        if depth is not None and memo_key in self._memo:  # a depth searched apart from the cache, before
            self._memo.move_to_end(memo_key)
            return {**self._memo[memo_key], "fen": board.fen()}
        apart = False
        # A full search in the cache answers without the engine (so while the add-on searches too): one at least as
        # deep for the settings' depth, as the cards are made; the very depth when one is asked (the cache keeps
        # the deepest search of a position, so a shallower depth is searched without it). The depth reported is the
        # one REACHED: a search cut by the time cap is shallower than asked.
        cached = self.cache.get_eval(fen_key(board.fen()), min_effort=asked)
        usable = cached if cached and cached.lines and (depth is None or cached.depth == asked) else None
        if usable is None and cached is not None and depth is not None:
            usable = self._eval_at(fen_key(board.fen()), asked)
        with ExitStack() if usable else self._engine(), self._factory(cfg) as an:
            if usable:
                ev = usable
            elif cached and hasattr(an, "sf"):  # deeper in the cache: search this depth apart
                ev = an.sf.lines(board, board.legal_moves.count(), depth=asked)
                apart = ev.depth >= asked and len(ev.lines) == board.legal_moves.count()
            else:
                ev = an.evaluate(board)
            graded, by_move = grade_eval(board, ev, an, cfg)
        white = board.turn == chess.WHITE
        moves = []
        for g in sorted(graded, key=lambda g: g.loss):
            line = by_move[g.move]
            moves.append(
                {
                    "move": board.san(chess.Move.from_uci(g.move)),
                    "uci": g.move,
                    "loss": round(g.loss, 2),
                    "nag": g.nag,
                    "symbol": NAG_SYMBOL.get(g.nag, ""),
                    "accepted": g.nag in ACCEPTED,
                    "win": round(line.score.win_pct(white), 2),
                    "eval": line.score.pgn(),
                    "mate": g.mate,
                    "material": g.material,
                    "pv": _san_line(board, line.moves),
                }
            )
        out = {
            "fen": board.fen(),
            "turn": "white" if white else "black",
            "depth": ev.depth,
            "depth_asked": cfg.annotate.sf_depth,
            "rules": {
                "good_move": cfg.annotate.good_move,
                "inaccuracy": cfg.annotate.inaccuracy,
                "sacrifice_points": cfg.annotate.sacrifice_points,
            },
            "moves": moves,
        }
        if apart:  # the cache won't keep it (it keeps the deeper one): remembered here, for the next card
            self._remember(memo_key, out)
        return out

    def _eval_at(self, key: str, depth: int) -> Eval | None:
        """A full search of exactly `depth` in either cache (the checks' own one may hold a deeper search while the
        add-on's has this depth)."""
        caches = [self.cache.own, self.cache.shared] if isinstance(self.cache, Overlay) else [self.cache]
        for c in caches:
            try:
                ev = c.get_eval(key, min_effort=depth)
            except (Unusable, sqlite3.OperationalError) as e:
                if _absent(e):
                    continue
                raise
            if ev and ev.lines and ev.depth == depth:
                return ev
        return None

    def notes(self) -> dict[str, str]:
        """key → PGN of every note: the collection's as the add-on published them, then the ones still waiting in
        the outbox (newer)."""
        out = dict(self.cache.published_notes() or {})
        for _seq, kind, data in self.cache.outbox():
            if kind == NOTE_KIND and isinstance(data, dict) and data.get("key") and data.get("pgn"):
                out[data["key"]] = data["pgn"]  # NoteSpec.to_json
        return out

    def card(self, ref: str, depth: int | None = None) -> dict[str, Any]:
        """The cards of a note, found by its key (`puzzle:…`, `guess:…`) or by the FEN of a card's position. With
        `depth`, each card's position is graded again (`grade`) and the differences listed: a candidate whose NAG
        changes, one that is no longer accepted or now is, and good moves the card doesn't have."""
        notes = self.notes()
        ref = ref.strip()
        found: list[tuple[str, Card]] = []
        if ref in notes:
            found = [(ref, c) for c in cards_of(notes[ref])]
        elif "/" not in ref:  # a key (a FEN always has '/')
            raise ValueError(f"no note with key {ref!r} among the {len(notes)} notes {NOTES_WHERE}")
        else:
            want = fen_key(_board(ref).fen())
            for key, pgn in notes.items():
                found += [(key, c) for c in cards_of(pgn) if fen_key(c.fen) == want]
        if not found:
            raise ValueError(f"no card for {ref!r} among the {len(notes)} notes {NOTES_WHERE}")
        cards = []
        for key, c in found:
            out = {"note": key, **c.to_json()}
            if depth is not None:
                out["recheck"] = self._recheck(c, depth)
            cards.append(out)
        return {"cards": cards}

    def _recheck(self, card: Card, depth: int) -> dict[str, Any]:
        graded = self.grade(card.fen, depth)
        now = {m["uci"]: m for m in graded["moves"]}
        changes = []
        for c in card.candidates:
            g = now.get(c["uci"])
            if g is None:
                continue
            if g["nag"] != c["nag"]:
                what = "changed"
                if c["accepted"] and not g["accepted"]:
                    what = "no longer accepted"
                elif g["accepted"] and not c["accepted"]:
                    what = "now accepted"
                changes.append(
                    {"move": c["move"], "card": c["symbol"], "now": g["symbol"], "loss": g["loss"], "what": what}
                )
        known = {c["uci"] for c in card.candidates}
        missing = [
            {"move": m["move"], "now": m["symbol"], "loss": m["loss"]}
            for m in graded["moves"]
            if m["accepted"] and m["uci"] not in known
        ]
        return {
            "depth": graded["depth"],
            "same": not changes and not missing,
            "changes": changes,
            "accepted_not_on_card": missing,
            "moves": graded["moves"],
        }
