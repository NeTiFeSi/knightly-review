"""Position evaluation with Stockfish, always with win/draw/loss (UCI_ShowWDL).

Two kinds of search:

- the **full search** (`evaluate`, depth `cfg.annotate.sf_depth`): one line per legal move (MultiPV = the number of legal
  moves). With a single line, Stockfish prunes the moves it thinks are worse and only bounds their scores;
  searching them all gives each move an exact score from the same search, so the loss of a move against the best
  one is comparable.
- the **annotation's search** (`annotate`): the two best lines (MultiPV=2), streamed and stopped by the rule of
  stopping.py once the grades it implies stop changing, so each position gets the depth it needs. A move played
  that isn't one of the two lines gets its line from a search over the played moves alone (`lines_of`,
  Stockfish's `searchmoves`, the same rule), unless the caller takes it from the position after the move.
  `scan` and `top` answer from it.
- a solution tree's **probe** (`probe`): the best lines down to the first one that is not a good move, a few
  lines at a time, stopped by `stopping.TreeStopper` and never deeper than the full search. The tree
  (follow.py) runs the full search only where it needs every move graded.

Full searches are cached by position and depth, the annotation's searches by position and `stopping.VERSION`
(probes: `stopping.TREE_VERSION`); a
cached full search answers `scan` and `top` for free. A search that the cache can't answer borrows a process from the shared pool
(broker.py), by priority: full searches as `CONFIRM`, scans as `SCAN`, unless the caller says otherwise.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Self

import chess
import chess.engine

from .. import locks
from .. import material as material_mod
from ..cache import Cache, fen_key
from ..config import Config
from ..http import Cancelled
from ..model import Eval, Line, NoWdl, Score
from ..progress import STOCKFISH as P_SF
from ..progress import Tracker
from . import stopping
from .broker import CONFIRM, SCAN, EngineError, Lease, Pool

log = logging.getLogger(__name__)

__all__ = ["MATED", "Analyser", "Engine", "EngineError"]

MATED = 10000  # |cp| used for a checkmated position (the side to move lost)
# Wall-clock cap of a full search, on top of its depth. Stockfish 19 can loop for hours inside one MultiPV line of a
# fixed-depth search (an extension chain to MAX_PLY, official-stockfish/Stockfish#7156), saying nothing; `movetime`
# is checked inside the search, so it ends that. Normal full searches take a few minutes at most: this only catches
# the stuck ones. A search cut by it keeps the depth it reached (see `Cache.put_eval`).
FULL_SEARCH_SECONDS = 600
# Seconds without a word from Stockfish after which a search is stopped (`Watchdog`). The loop above says nothing,
# while a healthy search keeps reporting: measured on the endgames that loop, healthy searches went at most ~20 s
# without a line (12 threads), and `stop` ended a looping one in 0.01 s. A search stopped this way keeps the depth it
# reached, as with the cap above; this one just catches it in a minute instead of ten.
SILENCE_SECONDS = 60
# Before each full search the hash (and the histories) are cleared: what is left there from the searches before is
# what sets most of those loops off. Replaying a won endgame's tree (120 full searches, 12 threads, 4 GB hash):
# kept, 49 stalled and the run took 50 min; cleared before each, 12 stalled and 21 min (clearing: 0.17 s each, and
# the healthy searches got faster too, 5.6 s against 10.6 s). The narrower searches (annotation, probes) never
# stalled and keep it: positions of the same game share it.
CLEAR_OPTION = "Clear Hash"  # Stockfish's button; does what ucinewgame does (search_clear)
PROBE_LINES = 4  # lines of each search of a solution tree's probe (`Engine.probe`)
win_pct = stopping.win_pct


def _clear_hash(proc) -> None:
    """Clear the hash and histories of `proc` (see `CLEAR_OPTION`), when the engine has the option."""
    if CLEAR_OPTION in getattr(proc, "options", {}):
        proc.configure({CLEAR_OPTION: None})


class Watchdog:
    """Stops a search (python-chess's analysis) once Stockfish has said nothing for `seconds`: `beat()` at each
    line it sends. `fired`: it stopped this one."""

    def __init__(self, analysis, seconds: float | None = None, clock=time.monotonic):
        self.analysis, self.seconds, self.clock = analysis, seconds or SILENCE_SECONDS, clock
        self.last = clock()
        self.fired = False
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._watch, name="knightly-stockfish-watchdog", daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._done.set()

    def beat(self) -> None:
        self.last = self.clock()

    def _watch(self) -> None:
        while not self._done.wait(min(1.0, self.seconds / 4)):
            if self.clock() - self.last > self.seconds:
                self.fired = True
                log.warning("Stockfish said nothing for %.0f s: stopping the search", self.seconds)
                self.analysis.stop()  # thread-safe in python-chess; Stockfish answers at once
                return


def _score(info: chess.engine.InfoDict) -> Score:
    pov = info["score"].white()
    if "wdl" not in info:
        raise NoWdl("the engine sent a score without WDL")
    w = info["wdl"].white()
    wdl = (w.wins, w.draws, w.losses)
    if pov.is_mate():
        return Score(mate=pov.mate(), wdl=wdl)
    return Score(cp=pov.score(), wdl=wdl)


def _game_eval(data: dict) -> dict:
    """A cached annotation search with its lines as `Line`s."""
    return {
        **data,
        "lines": [Line.from_json(l) for l in data["lines"]],
        "moves": {m: Line.from_json(l) for m, l in data.get("moves", {}).items()},
    }


def terminal(board: chess.Board) -> Score:
    if board.is_checkmate():
        white_lost = board.turn == chess.WHITE
        return Score(cp=-MATED if white_lost else MATED, wdl=(0, 0, 1000) if white_lost else (1000, 0, 0))
    return Score(cp=0, wdl=(0, 1000, 0))


class Engine:
    """Stockfish searches for one client, through the cache and the shared pool of processes."""

    def __init__(
        self,
        cfg: Config,
        cache: Cache,
        tracker: Tracker | None = None,
        cancel: threading.Event | None = None,
        *,
        pool: Pool | None = None,
        priority: int = CONFIRM,
        scan_priority: int = SCAN,
    ):
        """`pool`: the shared processes; None = a pool of one, for this client alone (closed with it), holding
        the cache's engine lease while it runs."""
        self.cfg, self.cache = cfg, cache
        self.own_pool = pool is None
        self.pool = pool if pool is not None else Pool(cfg, lease=Lease(cache))
        self.priority, self.scan_priority = priority, scan_priority
        self.calls = 0
        self.tracker = tracker  # told about every search (progress.py)
        self.cancel = cancel  # a search in progress stops when this is set
        self._announced = False

    @property
    def name(self) -> str:
        return self.pool.name

    def _search(
        self,
        board: chess.Board,
        depth: int | None,
        lines: int,
        t0: float,
        root: list[chess.Move] | None = None,
        priority: int = CONFIRM,
        nodes: int | None = None,
    ) -> list:
        """`lines` lines (of the `root` moves only, when given), to `depth` (None: no depth limit) or `nodes`,
        streaming progress to the tracker; stops at once on cancel. Holds the machine-wide Stockfish lock
        (locks.py) while it runs, waiting for another process of the user that is searching."""

        def waiting(holder: dict) -> None:
            who = f"process {holder.get('pid', '?')} ({holder.get('cwd', '?')})"
            log.info("waiting for Stockfish: %s is using it", who)
            if self.tracker:
                self.tracker.message(f"Waiting for Stockfish: {who} is using it", force=True)

        with (
            locks.hold(locks.STOCKFISH, self.cancel, on_wait=waiting),
            self.pool.acquire(priority, self.cancel) as proc,
        ):
            if self.tracker and not self._announced:
                self._announced = True
                self.tracker.engine(P_SF, name=self.pool.name, enabled=True)
            limit = chess.engine.Limit(depth=depth, nodes=nodes, time=FULL_SEARCH_SECONDS)
            _clear_hash(proc)
            with proc.analysis(board, limit, multipv=lines, root_moves=root) as a, Watchdog(a) as dog:
                for info in a:
                    dog.beat()
                    if self.cancel is not None and self.cancel.is_set():
                        a.stop()
                        raise Cancelled()
                    if self.tracker and "depth" in info:
                        self.tracker.search_progress(
                            P_SF,
                            depth=int(info.get("depth", 0)),
                            nodes=int(info.get("nodes", 0)),
                            nps=int(info.get("nps", 0)),
                            ms=round(info.get("time", time.monotonic() - t0) * 1000),
                        )
                return [dict(i) for i in a.multipv]

    def evaluate(self, board: chess.Board) -> Eval:
        """`board` searched to `cfg.annotate.sf_depth` with one line per legal move, best first (from the cache when the
        position was searched that deep already)."""
        key = fen_key(board.fen())
        depth = self.cfg.annotate.sf_depth
        ev = self.cache.get_eval(key, min_effort=depth)
        if ev:
            if self.tracker:
                self.tracker.search_end(P_SF, cached=True)
            return ev
        lines = board.legal_moves.count()
        if self.tracker:
            self.tracker.search_start(P_SF, board.fen(), board.ply(), lines, depth)
        t0 = time.monotonic()
        try:
            infos = self._search(board, depth, lines, t0, priority=self.priority)
        except BaseException:
            if self.tracker:
                self.tracker.search_end(P_SF, ms=round((time.monotonic() - t0) * 1000))
            raise
        if self.tracker:
            self.tracker.search_end(P_SF, ms=max(1, round((time.monotonic() - t0) * 1000)))
        result = [Line(_score(i), [m.uci() for m in i.get("pv", [])]) for i in infos if "score" in i]
        # The depth REACHED: the shallowest line (a search stopped early, e.g. by FULL_SEARCH_SECONDS, has lines
        # one depth short). Never `depth`, the one asked for.
        ev = Eval(depth=int(min(i.get("depth", 0) for i in infos)), lines=result, source="stockfish")
        self.calls += 1
        self.cache.put_eval(key, ev)
        return ev

    def lines(self, board: chess.Board, lines: int, depth: int | None = None, nodes: int | None = None) -> Eval:
        """The `lines` best lines of `board`, best first, searched to `depth` and/or `nodes` as asked (a hash
        cleared first, as for a full search), never from the cache and not saved by it (the caller may save a whole
        full search): a search of the caller's choosing, for tools that inspect positions (checks.py)."""
        t0 = time.monotonic()
        infos = self._search(board, depth, lines, t0, priority=self.priority, nodes=nodes)
        self.calls += 1
        result = [
            Line(_score(i), [m.uci() for m in i.get("pv", [])], int(i.get("depth", 0))) for i in infos if "score" in i
        ]
        return Eval(depth=int(min((i.get("depth", 0) for i in infos), default=0)), lines=result, source="stockfish")

    # --- the annotation's search: MultiPV=2, streamed until the stopping rule says enough (stopping.py)
    def _stream(
        self,
        board: chess.Board,
        lines: int,
        stopper,
        root: list[chess.Move] | None = None,
        limit: chess.engine.Limit | None = None,
        priority: int | None = None,
    ) -> tuple:
        """Search `board` with `lines` lines (of the `root` moves only, when given), checking `stopper` at each
        completed depth, within `limit` (default: `stopping.N_MAX` nodes). Returns (the last checkpoint, nodes
        used); the checkpoint is None if no depth completed. `priority`: in the pool (default: a scan's)."""
        n = min(lines, len(root) if root else board.legal_moves.count())
        if self.tracker:
            self.tracker.search_start(P_SF, board.fen(), board.ply(), n, stopping.D_MIN)
        t0 = time.monotonic()
        last: stopping.Checkpoint | None = None
        nodes = 0

        def waiting(holder: dict) -> None:
            if self.tracker:
                who = f"process {holder.get('pid', '?')} ({holder.get('cwd', '?')})"
                self.tracker.message(f"Waiting for Stockfish: {who} is using it", force=True)

        try:
            with (
                locks.hold(locks.STOCKFISH, self.cancel, on_wait=waiting),
                self.pool.acquire(self.scan_priority if priority is None else priority, self.cancel) as proc,
                proc.analysis(
                    board, limit or chess.engine.Limit(nodes=stopping.N_MAX), multipv=n, root_moves=root
                ) as a,
                Watchdog(a) as dog,
            ):
                cur: dict[int, dict] = {}
                for info in a:
                    dog.beat()
                    if self.cancel is not None and self.cancel.is_set():
                        a.stop()
                        raise Cancelled()
                    nodes = int(info.get("nodes", nodes))
                    if self.tracker and "depth" in info:
                        self.tracker.search_progress(
                            P_SF,
                            depth=int(info.get("depth", 0)),
                            nodes=nodes,
                            nps=int(info.get("nps", 0)),
                            ms=round(info.get("time", time.monotonic() - t0) * 1000),
                        )
                    if "score" not in info or not info.get("pv") or info.get("lowerbound") or info.get("upperbound"):
                        continue
                    k = int(info.get("multipv", 1))
                    cur[k] = info
                    if k != n or len(cur) < n or len({int(cur[i]["depth"]) for i in range(1, n + 1)}) != 1:
                        continue
                    d = int(info["depth"])
                    cp = stopping.Checkpoint(
                        d, nodes, [Line(_score(cur[i]), [m.uci() for m in cur[i]["pv"]], d) for i in range(1, n + 1)]
                    )
                    last = cp
                    if stopper.done(cp):
                        a.stop()
                        break
                else:  # the engine reached N_MAX by itself, or went silent (`Watchdog`)
                    stopper.why = stopper.why or ("silent" if dog.fired else "capped")
        finally:
            if self.tracker:
                self.tracker.search_end(P_SF, ms=max(1, round((time.monotonic() - t0) * 1000)))
        self.calls += 1
        return last, nodes

    def _stopper(self, board: chess.Board, moves=(), best: Line | None = None) -> stopping.Stopper:
        return stopping.Stopper(
            board.turn == chess.WHITE,
            self.cfg.annotate.good_move,
            stopping.thresholds(self.cfg),
            set(moves),
            best,
        )

    def annotate(self, board: chess.Board, moves=(), deeper: int = 0) -> dict:
        """The annotation's search of `board`: {"lines": the 2 best (Line), "depth", "nodes", "why", "moves"} (cached by
        position under `stopping.VERSION`). `moves`: the moves played there, whose loss class is part of the
        decision. `deeper`: search again `deeper` depths past the cached one (a loss near a threshold)."""
        key = fen_key(board.fen())
        data = self.cache.get_game_eval(key, stopping.VERSION)
        if data is not None and not deeper:
            if self.tracker:
                self.tracker.search_end(P_SF, cached=True)
            return _game_eval(data)
        if data is not None:
            stopper = stopping.Until(int(data["depth"]) + deeper)
        else:
            stopper = self._stopper(board, moves)
        cp, nodes = self._stream(board, 2, stopper)
        if cp is None:
            raise EngineError("Stockfish finished no depth")
        data = {
            **(data or {}),
            "lines": [l.to_json() for l in cp.lines],
            "depth": cp.depth,
            "nodes": nodes,
            "why": stopper.why or "capped",
        }
        self.cache.put_game_eval(key, stopping.VERSION, data)
        return _game_eval(data)

    def lines_of(self, board: chess.Board, moves: list[str]) -> dict[str, Line]:
        """The line of each of `moves`: from the position's two best lines, else from a search over those moves
        alone (`searchmoves`), stopped by the same rule against the best line (cached with the position)."""
        ev = self.annotate(board, moves)
        by = {l.moves[0]: l for l in ev["lines"] if l.moves}
        by.update(ev["moves"])
        need = [m for m in dict.fromkeys(moves) if m not in by]
        if need:
            stopper = self._stopper(board, need, best=ev["lines"][0])
            cp, _ = self._stream(board, len(need), stopper, [chess.Move.from_uci(m) for m in need])
            if cp is not None:
                key = fen_key(board.fen())
                data = self.cache.get_game_eval(key, stopping.VERSION) or {}
                found = {l.moves[0]: l for l in cp.lines if l.moves}
                data["moves"] = {**data.get("moves", {}), **{m: l.to_json() for m, l in found.items()}}
                self.cache.put_game_eval(key, stopping.VERSION, data)
                by.update(found)
        return {m: by[m] for m in moves if m in by}

    # --- a solution tree's probe: the good moves and the first other one, no more (follow.py)
    def probe(self, board: chess.Board, good: float, gap: float | None = None) -> Eval:
        """The best lines of `board`, best first, down to the first move that is not a good one (a loss over
        `good`), or every legal move when they are all good. A cached full search answers it for free.

        The search runs `PROBE_LINES` lines at a time: when all of them are good moves, the next search takes the
        moves not seen yet (`searchmoves`), against the best line found. Each search stops by
        `stopping.TreeStopper` (`gap`: the solver's GAP, which it tells apart), and never goes deeper than the full
        search (`sf_depth`). Cached by position under `stopping.TREE_VERSION` and the `good`/`gap` asked."""
        key = fen_key(board.fen())
        depth = self.cfg.annotate.sf_depth
        full = self.cache.get_eval(key, min_effort=depth)
        if full and full.lines:
            if self.tracker:
                self.tracker.search_end(P_SF, cached=True)
            return full
        ask = {"good": good, "gap": gap, "depth": depth}
        data = self.cache.get_tree_eval(key, stopping.TREE_VERSION)
        if data is not None and data.get("ask") == ask:
            if self.tracker:
                self.tracker.search_end(P_SF, cached=True)
            return Eval.from_json(data)
        white = board.turn == chess.WHITE
        limit = chess.engine.Limit(depth=depth, nodes=stopping.N_MAX, time=FULL_SEARCH_SECONDS)
        lines: list[Line] = []
        left = list(board.legal_moves)
        nodes = 0
        while left:
            best = lines[0] if lines else None
            stopper = stopping.TreeStopper(white, good, gap, best)
            n = min(PROBE_LINES, len(left))
            cp, used = self._stream(board, n, stopper, left if best else None, limit, self.priority)
            nodes += used
            if cp is None:
                raise EngineError("Stockfish finished no depth")
            lines += cp.lines
            seen = {l.moves[0] for l in cp.lines}
            left = [m for m in left if m.uci() not in seen]
            top = win_pct(lines[0], white)
            if best is None and cp.lines[0].score.mate is not None:
                break  # a forced mate ends the tree's line: nothing else is needed
            if any(top - win_pct(l, white) > good + 1e-9 for l in cp.lines):
                break  # the first move that is not a good one: enough
        lines.sort(key=lambda l: -win_pct(l, white))
        ev = Eval(depth=min(l.depth or 0 for l in lines), lines=lines, source="probe")
        self.cache.put_tree_eval(key, stopping.TREE_VERSION, {**ev.to_json(), "ask": ask, "nodes": nodes})
        return ev

    def scan(self, board: chess.Board, moves: list[str]) -> tuple[Line, dict[str, Line]]:
        """(the best line, the line of each of `moves`): from a full search when the cache has one, else from the
        annotation's search (`annotate`, `lines_of`)."""
        full = self.cache.get_eval(fen_key(board.fen()), min_effort=self.cfg.annotate.sf_depth)
        if full and full.lines:
            by = {l.moves[0]: l for l in full.lines if l.moves}
            return full.lines[0], {m: by[m] for m in moves if m in by}
        best = self.annotate(board, moves)["lines"][0]
        return best, self.lines_of(board, moves)

    def top(self, board: chess.Board, lines: int) -> Eval:
        """The `lines` (at most 2) best lines of `board`, best first: from a full search when the cache has one, else
        from the annotation's search."""
        n = min(lines, board.legal_moves.count())
        full = self.cache.get_eval(fen_key(board.fen()), min_effort=self.cfg.annotate.sf_depth)
        if full and full.lines:
            return Eval(full.depth, full.lines[:n], full.source)
        ev = self.annotate(board)
        return Eval(ev["depth"], ev["lines"][:n], "stockfish")

    def close(self) -> None:
        if self.own_pool:
            self.pool.close()


class Analyser:
    """The engine, as the stages use it. Not thread-safe: use one per worker thread."""

    def __init__(
        self,
        cfg: Config,
        cache: Cache,
        cancel: threading.Event | None = None,
        tracker: Tracker | None = None,
        *,
        pool: Pool | None = None,
        priority: int = CONFIRM,
        scan_priority: int = SCAN,
    ):
        """`pool`: the shared Stockfish processes (None: one of its own); `priority`/`scan_priority`: how urgent
        this client's full searches and scans are against the other clients of the pool."""
        self.cfg = cfg
        self.cache = cache
        self.cancel = cancel or threading.Event()
        self.tracker = tracker
        self.sf = Engine(cfg, cache, tracker, self.cancel, pool=pool, priority=priority, scan_priority=scan_priority)
        if tracker:
            tracker.engine(P_SF, enabled=True)

    @property
    def stats(self) -> dict:
        return {"stockfish_runs": self.sf.calls}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.sf.close()

    def _check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled()

    def evaluate(self, board: chess.Board) -> Eval:
        """Every legal move of `board` with its score and line, best first. A finished game has one empty line."""
        self._check()
        if board.is_game_over():
            return Eval(depth=99, lines=[Line(terminal(board), [])], source="rules")
        return self.sf.evaluate(board)

    def scan(self, board: chess.Board, moves: list[str]) -> tuple[Line, dict[str, Line]]:
        """The cheap first look: (the best line, the line of each of `moves`), see `Engine.scan`. A finished game
        has nothing to compare: its one empty line, and no move."""
        self._check()
        if board.is_game_over():
            line = Line(terminal(board), [])
            return line, {}
        return self.sf.scan(board, moves)

    def annotate(self, board: chess.Board, moves=(), deeper: int = 0) -> dict:
        """The annotation's search (see `Engine.annotate`); a finished game has one empty line."""
        self._check()
        if board.is_game_over():
            return {"lines": [Line(terminal(board), [], 0)], "depth": 0, "nodes": 0, "why": "over", "moves": {}}
        return self.sf.annotate(board, moves, deeper)

    def top(self, board: chess.Board, lines: int) -> Eval:
        """The `lines` (at most 2) best lines (see `Engine.top`); a finished game has one empty line."""
        self._check()
        if board.is_game_over():
            return Eval(depth=99, lines=[Line(terminal(board), [])], source="rules")
        return self.sf.top(board, lines)

    def quick(self, board: chess.Board, depth: int) -> Eval:
        """The best line of `board` from a search to `depth`, uncached: a cheap look (target.py)."""
        self._check()
        return self.sf.lines(board, 1, depth=depth)

    def probe(self, board: chess.Board, good: float, gap: float | None = None) -> Eval:
        """The good moves of `board` and the first other one (see `Engine.probe`); a finished game has one empty
        line."""
        self._check()
        if board.is_game_over():
            return Eval(depth=99, lines=[Line(terminal(board), [])], source="rules")
        return self.sf.probe(board, good, gap)

    def material(self, board: chess.Board) -> dict[str, int]:
        """The material engine's value of every legal move of `board` (`material.move_values`), from the cache when
        it has them."""
        key = fen_key(board.fen())
        values = self.cache.get_materials(key, material_mod.VERSION)
        if values is None:
            values = material_mod.move_values(board)
            self.cache.put_materials(key, material_mod.VERSION, values)
        return values

    def cached(self, board: chess.Board) -> Eval | None:
        """The position's search when it is in the cache already (never starts one)."""
        return self.cache.get_eval(fen_key(board.fen()), min_effort=self.cfg.annotate.sf_depth)
