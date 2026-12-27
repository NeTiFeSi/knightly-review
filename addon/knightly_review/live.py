"""The threads that search for the back of a card: `Live` the position it shows, `Judge` a game being played on it. They
know nothing of Anki."""

from __future__ import annotations

import contextlib
import functools
import logging
import threading
import time
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

from . import settings
from .engine import shared
from .vendor import chess as v_chess
from .vendor.chess import engine as v_engine
from .vendor.knightly import explore, http, moveinfo, walk
from .vendor.knightly.cache import SqliteCache
from .vendor.knightly.engine.search import evals as evals_of
from .vendor.knightly.winpct import Eval

log = logging.getLogger(__name__)

PUSH_EVERY = 0.4  # seconds between two updates of the card


class Listener(Protocol):
    """What `Live` found, told on its thread. `generation`: which `look` it is of."""

    def report(
        self, generation: int, depth: int, evals: dict, policy: list, wdl: float | None, deepening: int
    ) -> None: ...

    def deepened(self, board: Any, depth: int, evals: dict, policy: list) -> None:
        """A deeper search of another position of the game."""

    def replied(self, generation: int, moves: list) -> None: ...

    def threatened(self, generation: int, moves: list) -> None: ...

    def failed(self, generation: int, message: str) -> None: ...


class Maia:
    """Maia-3, opened when first asked for, and again after a failure or when another model is set."""

    def __init__(self, opts: Any):
        self.opts = opts
        self._maia: Any = None
        self._model = ""

    def get(self) -> Any:
        if self._maia is None or self._model != self.opts.maia_model:
            self._maia, self._model = None, self.opts.maia_model
            self._maia = walk.open_maia(self.opts)
        return self._maia

    def drop(self) -> None:
        self._maia = None


class Live:
    """One thread with its own Maia-3, on the shared Stockfish. It analyses the position asked for last; once that is deep enough
    or a forced mate, it deepens the game's other positions, and then comes back to it without a limit. What it finds
    is kept in the cache, so a position is not searched again from nothing the next time. It gives way when the engine is
    wanted for something else, and then takes up the same position again."""

    def __init__(self, opts: Any, ratings: dict, mine: bool, listener: Listener):
        self.opts, self.ratings, self.mine, self.listener = opts, ratings, mine, listener
        self.with_threats = False  # whether the card shows them
        self._replies: dict[str, list] = {}
        self._threats: dict[str, list] = {}
        self._cond = threading.Condition()
        self._target: tuple[int, Any, list] | None = None
        self._generation = 0
        self._search: Any = None
        self._closed = False
        self._interrupted = False
        self._held = False
        self._depths = explore.Depths()
        threading.Thread(target=self._run, name="knightly-live", daemon=True).start()

    def look(self, board: Any, positions: list) -> int:
        """`positions`: the game's, as `explore.positions` gives them."""
        with self._cond:
            self._generation += 1
            self._target = (self._generation, board, positions)
            self._stop_search()
            self._cond.notify()
            return self._generation

    def pause(self) -> int:
        """Stop searching until the next `look`."""
        with self._cond:
            self._generation += 1
            self._target = None
            self._stop_search()
            return self._generation

    def hold(self, held: bool) -> None:
        """While held, nothing is searched; then the last position is taken up again."""
        with self._cond:
            self._held = held
            self._cond.notify()
        if held:
            self._interrupt()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._stop_search()
            self._cond.notify()

    def _stop_search(self) -> None:
        """With `_cond` held."""
        if self._search is not None:
            with contextlib.suppress(Exception):  # the engine may be dead; the thread finds out by itself
                self._search.stop()

    def _interrupt(self) -> None:
        with self._cond:
            self._interrupted = True
            self._stop_search()

    def _current(self, generation: int) -> bool:
        with self._cond:
            return generation == self._generation and not self._closed and not self._interrupted

    def _run(self) -> None:
        maia, cache = Maia(self.opts), None
        try:
            while True:
                with self._cond:
                    while (self._target is None or self._held) and not self._closed:
                        self._cond.wait()
                    if self._closed or self._target is None:
                        return
                    target, self._target = self._target, None
                    self._interrupted = False
                generation, board, positions = target
                try:
                    model = maia.get()
                    if cache is None:
                        settings.USER_FILES.mkdir(exist_ok=True)
                        cache = SqliteCache(settings.CACHE_PATH)
                    with (
                        contextlib.suppress(http.Cancelled),
                        shared.use(self.opts, self._interrupt, functools.partial(self._current, generation)) as engine,
                    ):
                        self._analyse(engine, model, cache, generation, board, positions)
                except Exception as e:  # not tried again until the next `look`
                    log.exception("the live analysis failed")
                    maia.drop()
                    self.listener.failed(generation, f"Stockfish or Maia-3 stopped: {e}")
                    continue
                with self._cond:
                    if self._interrupted and generation == self._generation:
                        self._target = target
        finally:
            if cache is not None:
                cache.close()

    def _cached(self, cache: Any, board: Any) -> tuple[int, dict] | None:
        found = cache.get("live:" + board.epd())
        if not found:
            return None
        evals = {
            v_chess.Move.from_uci(uci): Eval(cp=cp, mate=mate, winner=winner)
            for uci, cp, mate, winner in found["lines"]
        }
        return found["depth"], evals

    def _keep(self, cache: Any, board: Any, depth: int, evals: dict) -> None:
        epd = board.epd()
        best = next(iter(evals.values()))
        if depth > self._depths.depth(epd):
            lines = [[m.uci(), e.cp, e.mate, e.winner] for m, e in evals.items()]
            cache.set("live:" + epd, {"depth": depth, "lines": lines})
        self._depths.note(epd, depth, best.mate is not None)

    def _policy(self, maia: Any, board: Any) -> list:
        me = board.turn
        return maia.policy(board, self.ratings[me], self.ratings[not me])

    def _analyse(self, engine: Any, maia: Any, cache: Any, generation: int, board: Any, positions: list) -> None:
        wdl = moveinfo.outcome(board, maia, self.ratings)
        boards = {b.epd(): b for b, _, _ in positions}
        for b, depth, mate in positions:
            self._depths.note(b.epd(), depth, mate)
            kept = self._cached(cache, b)
            if kept:
                self._depths.note(b.epd(), kept[0], next(iter(kept[1].values())).mate is not None)
        over = board.is_game_over()
        here = board.epd()
        policy = [] if over else self._policy(maia, board)
        shown = 0
        if not over and board.turn != self.mine:
            self._judge_replies(engine, generation, board, policy)
        if not over:
            kept = self._cached(cache, board)
            if kept:
                shown = kept[0]
                self.listener.report(generation, *kept, policy, wdl, 0)
            if board.turn == self.mine:
                self._judge_replies(engine, generation, board, policy)
            if self.with_threats:
                self._find_threats(engine, maia, generation, board)
            if not self._depths.settled(here):
                shown = self._show(engine, cache, generation, board, policy, wdl, explore.DEEP, shown)
        while self._current(generation):
            waiting = [e for e in self._depths.open(boards) if e != here]
            if not waiting:
                break
            other = boards[waiting[0]]
            if shown:
                kept = self._cached(cache, board)
                if kept:
                    self.listener.report(generation, *kept, policy, wdl, len(waiting))
            latest: tuple[int, dict] | None = None
            for latest in self._lines(engine, generation, other, self._depths.target(waiting[0])):
                pass
            if latest:
                self._keep(cache, other, *latest)
                self.listener.deepened(other, *latest, self._policy(maia, other))
            elif self._current(generation):  # nothing came of it: don't ask again
                self._depths.note(waiting[0], explore.DEEP, False)
        if not over and self._current(generation):
            self._show(engine, cache, generation, board, policy, wdl, None, shown)

    def _judge_replies(self, engine: Any, generation: int, board: Any, policy: list) -> None:
        """The card draws Maia-3's likely moves, which may not be among Stockfish's lines: a quick search says what each
        is worth. On the opponent's turn it is of every move; on the player's only of these and the best two (a move
        is marked against another one), so that the analysis starts soon."""
        epd = board.epd()
        if epd not in self._replies:
            moves = None
            if board.turn == self.mine:
                best = self._quick(engine, generation, board, 2)
                if not best:
                    return
                moves = list(dict.fromkeys([*explore.likely(policy), *best]))
            evals = self._quick(engine, generation, board, len(moves or list(board.legal_moves)), moves)
            if not evals:
                return
            self._replies[epd] = explore.replies(board, evals, policy)
        self.listener.replied(generation, self._replies[epd])

    def _find_threats(self, engine: Any, maia: Any, generation: int, board: Any) -> None:
        """What the side that is not to move would win by a move now: quick searches of the position as it is, and of it
        with the other side to move."""
        epd = board.epd()
        if epd not in self._threats:
            other, found = explore.passed(board), []
            if other is not None:
                seconds = explore.THREAT_SECONDS
                now = self._quick(engine, generation, board, 1, seconds=seconds)
                lines = min(explore.THREAT_LINES, other.legal_moves.count())
                evals = self._quick(engine, generation, other, lines, seconds=seconds)
                first = list(evals.values())
                policy = self._policy(maia, other)
                missing = [m for m in explore.likely(policy) if m not in evals]
                if missing:
                    evals |= self._quick(engine, generation, other, len(missing), missing, seconds)
                if not now or not self._current(generation):
                    return
                evals = dict(sorted(evals.items(), key=lambda e: explore.rank(e[1], other.turn), reverse=True))
                found = explore.threats(other, next(iter(now.values())), first, evals, policy)
            self._threats[epd] = found
        self.listener.threatened(generation, self._threats[epd])

    def _quick(
        self,
        engine: Any,
        generation: int,
        board: Any,
        lines: int,
        moves: list | None = None,
        seconds: float | None = None,
    ) -> dict:
        """The evaluations of a search to `REPLY_DEPTH`, best first; none if it was interrupted."""
        with self._cond:
            if not self._current(generation):
                return {}
            limit = v_engine.Limit(depth=explore.REPLY_DEPTH, time=seconds)
            running = self._search = engine.analysis(board, limit, multipv=lines, root_moves=moves)
        try:
            with running:
                running.wait()
                infos = running.multipv
        finally:
            with self._cond:
                self._search = None
        if not self._current(generation):
            return {}
        return evals_of(infos)

    def _lines(
        self, engine: Any, generation: int, board: Any, depth: int | None
    ) -> Generator[tuple[int, dict], None, None]:
        @contextlib.contextmanager
        def search(lines: int) -> Iterator[Any]:
            with self._cond:
                if not self._current(generation):
                    running = None
                else:
                    limit = v_engine.Limit(depth=depth)
                    running = self._search = engine.analysis(board, limit, multipv=lines)
            if running is None:
                yield ()
                return
            try:
                with running:
                    yield running
            finally:
                with self._cond:
                    self._search = None

        return explore.live_lines(board, search)

    def _show(
        self,
        engine: Any,
        cache: Any,
        generation: int,
        board: Any,
        policy: list,
        wdl: Any,
        depth: int | None,
        shown: int,
    ) -> int:
        """Search the position on the card, reporting what is deeper than `shown`. A limited search also ends at a
        forced mate. Returns the depth shown in the end."""
        sent, latest = 0.0, None
        lines = self._lines(engine, generation, board, depth)
        with contextlib.closing(lines):
            for reached, evals in lines:
                if reached < shown:
                    continue
                latest = (reached, evals)
                if time.monotonic() - sent >= PUSH_EVERY:
                    self.listener.report(generation, reached, evals, policy, wdl, 0)
                    self._keep(cache, board, reached, evals)
                    sent, latest, shown = time.monotonic(), None, reached
                mate = next(iter(evals.values())).mate is not None
                if depth is not None and mate and reached >= explore.MATE_SETTLED:
                    break
        if latest:
            self.listener.report(generation, *latest, policy, wdl, 0)
            self._keep(cache, board, *latest)
            shown = latest[0]
        return shown


class Judge:
    """Stockfish and Maia-3 for a game being played on the card, on a thread of their own, opened when first asked."""

    def __init__(self, opts: Any):
        self.opts = opts
        self.maia = Maia(opts)
        self._closed = threading.Event()
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="knightly-play")

    def assess(self, board: Any, ratings: dict, done: Callable[[dict], None]) -> None:
        def work() -> None:
            if self._closed.is_set():
                return
            try:
                maia = self.maia.get()
                with shared.use(self.opts, wanted=lambda: not self._closed.is_set()) as engine:
                    found = explore.assess(board, engine, maia, ratings)
            except http.Cancelled:
                return
            except Exception as e:
                log.exception("a move could not be judged")
                self.maia.drop()
                found = {"error": str(e) or type(e).__name__}
            done(found)

        self._worker.submit(work)

    def close(self) -> None:
        self._closed.set()
        self._worker.submit(self.maia.drop)
        self._worker.shutdown(wait=False)
