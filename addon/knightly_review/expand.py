"""Stockfish and Maia-3 behind the back of a card.

While the back is shown, a `Session` holds the card's game in memory. Stockfish analyses the position the card is at
and the results go to the card as they deepen; moves and comments the player adds grow the game. Nothing is written
until the player saves, from the card or when asked on leaving it, except that a mistake which turns out to hold loses
its mark and its card then.
"""

from __future__ import annotations

import contextlib
import html
import io
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from anki.collection import OpChanges
from aqt import gui_hooks, mw
from aqt.reviewer import Reviewer
from aqt.utils import askUser, tooltip

from . import collection as kc
from . import settings
from .engine import shared
from .vendor import chess as v_chess
from .vendor.chess import engine as v_engine
from .vendor.chess import pgn as v_pgn
from .vendor.knightly import database, explore, http, moveinfo, nags, pgnfiles, reach, walk
from .vendor.knightly.cache import SqliteCache
from .vendor.knightly.winpct import Eval

log = logging.getLogger(__name__)

PREFIX = "knightly:"
ARROWS = "knightlyArrows"  # in Anki's profile: whose arrows the back shows
EFFECTS = "knightlyEffects"  # the same for the volume of the sounds, and whether messages are shown
PUSH_EVERY = 0.4  # seconds between two updates of the card


def _ours(card: Any) -> bool:
    return card is not None and card.note_type()["name"] == kc.MODEL


def _field_text(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", re.sub(r"<br\s*/?>", "\n", value)))


def _send(data: dict[str, Any]) -> None:
    if mw.reviewer and mw.reviewer.web:
        mw.reviewer.web.eval(f"window.KnightlyGame && window.KnightlyGame.message({json.dumps(data)})")


class _Maia:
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

    def __init__(
        self,
        opts: Any,
        ratings: dict,
        mine: bool,
        report: Callable[..., None],
        deepened: Callable[..., None],
        replies: Callable[..., None],
        threats: Callable[..., None],
    ):
        self.opts, self.ratings, self.mine = opts, ratings, mine
        self.report, self.deepened, self.replies, self.threats = report, deepened, replies, threats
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

    def pause(self) -> None:
        """Stop searching until the next `look`."""
        with self._cond:
            self._generation += 1
            self._target = None
            self._stop_search()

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
        maia, cache = _Maia(self.opts), None
        try:
            while True:
                with self._cond:
                    while (self._target is None or self._held) and not self._closed:
                        self._cond.wait()
                    if self._closed:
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
                        shared.use(self.opts, self._interrupt, lambda g=generation: self._current(g)) as engine,
                    ):
                        self._analyse(engine, model, cache, generation, board, positions)
                except Exception as e:  # not tried again until the next `look`
                    log.exception("the live analysis failed")
                    maia.drop()
                    self._failed(generation, f"Stockfish or Maia-3 stopped: {e}")
                    continue
                with self._cond:
                    if self._interrupted and generation == self._generation:
                        self._target = target
        finally:
            if cache is not None:
                cache.close()

    def _failed(self, generation: int, message: str) -> None:
        def on_main() -> None:
            with self._cond:
                wanted = generation == self._generation and not self._closed
            if wanted:
                _send({"type": "error", "error": message})

        mw.taskman.run_on_main(on_main)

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
                self.report(generation, *kept, policy, wdl, 0)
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
                    self.report(generation, *kept, policy, wdl, len(waiting))
            latest = None
            for latest in self._lines(engine, generation, other, self._depths.target(waiting[0])):
                pass
            if latest:
                self._keep(cache, other, *latest)
                self.deepened(other, *latest, self._policy(maia, other))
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
        self.replies(generation, self._replies[epd])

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
        self.threats(generation, self._threats[epd])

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
        return {i["pv"][0]: Eval.of(i["score"]) for i in infos if i.get("pv") and "score" in i}

    def _lines(self, engine: Any, generation: int, board: Any, depth: int | None) -> Iterator[Any]:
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
                    self.report(generation, reached, evals, policy, wdl, 0)
                    self._keep(cache, board, reached, evals)
                    sent, latest, shown = time.monotonic(), None, reached
                mate = next(iter(evals.values())).mate is not None
                if depth is not None and mate and reached >= explore.MATE_SETTLED:
                    break
        if latest:
            self.report(generation, *latest, policy, wdl, 0)
            self._keep(cache, board, *latest)
            shown = latest[0]
        return shown


class Judge:
    """Stockfish and Maia-3 for a game being played on the card, on a thread of their own, opened when first asked."""

    def __init__(self, opts: Any):
        self.opts = opts
        self.maia = _Maia(opts)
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

        def work() -> None:
            self.maia.drop()

        self._worker.submit(work)
        self._worker.shutdown(wait=False)


# (folder, accounts and filters; what it was last brought up to date with; it)
_index: tuple[Any, Any, Any] | None = None
_index_lock = threading.Lock()


def _database(opts: Any) -> Any:
    """Your games by position. Only what changed is read; the index is not built again, which takes long."""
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


class Session:
    def __init__(self, note: Any, opts: Any, mine: bool):
        self.opts = opts
        self.nid, self.key = note.id, note["Key"]
        self.source = self.key.split("-", 1)[0]
        self.file = pgnfiles.existing(Path(opts.pgn_dir).expanduser()).get(self.key)
        text = self.file.read_text(encoding="utf-8-sig") if self.file else _field_text(note["PGN"])
        self.game = _read(text)
        self.dirty = False
        self.held = explore.Held(self.game, opts.depth)
        self.told = False  # that the card on screen is about to go
        self.busy = False
        self.adding = ""  # the action being worked on, while busy
        self.waiting: list[tuple[list[str], str, str]] = []
        self.written: list[tuple[list[str], str]] = []  # comments made while busy
        self.path: list[str] = []
        self.generation = -1
        self.grower = shared.per_search(opts, threading.Event())
        self.judge = Judge(opts)
        self.live = Live(
            opts,
            explore.game_ratings(self.game.headers, self.source),
            mine,
            self._report,
            self._deepened,
            self._replied,
            self._threatened,
        )
        self.live.with_threats = _shows_threats()

    def open(self, path: list[str]) -> None:
        self.path = path
        board = self._look()

        def done(future: Any) -> None:
            if _session is not self or self.path != path:
                return
            try:
                data = future.result().at(board)
            except Exception:
                log.exception("the game database could not be read")
                return
            _send({"type": "database", "path": path, "data": data})

        mw.taskman.run_in_background(lambda: _database(self.opts), done, uses_collection=False)

    def _look(self) -> Any:
        board = explore.find(self.game, self.path).board()
        self.generation = self.live.look(board, explore.positions(self.game, self.opts.depth))
        return board

    def show_threats(self, on: bool) -> None:
        if on == self.live.with_threats:
            return
        self.live.with_threats = on
        if on and self.generation >= 0:  # the search under way was begun without them
            self._look()

    def assess(self, request: int, path: list[str], moves: list[str]) -> None:
        board = explore.find(self.game, path).board()
        for uci in moves:
            board.push_uci(uci)

        def done(found: dict) -> None:
            def on_main() -> None:
                if _session is self:
                    _send({"type": "assessed", "id": request, **found})

            mw.taskman.run_on_main(on_main)

        self.judge.assess(board, explore.game_ratings(self.game.headers, self.source), done)

    def add(self, path: list[str], action: str, move: str) -> None:
        if self.busy:
            self.waiting.append((path, action, move))
            if action == "move" and self.adding == "auto":  # can take a minute, and the player is waiting
                self.adding = ""
                self.grower.stop()
                self.grower = shared.per_search(self.opts, threading.Event())
            return
        copy, grower = _read(str(self.game)), self.grower
        self.busy, self.adding = True, action
        self.live.hold(True)  # what it finds meanwhile would not be shown

        def work() -> list[str]:
            return explore.expand(copy, self.source, path, action, move, self.opts, grower, grower.cancel)

        def done(future: Any) -> None:
            self.busy = False
            self.live.hold(False)
            if _session is not self:
                return
            written, self.written = self.written, []
            here = self.path
            try:
                shown = future.result()
            except http.Cancelled:  # for a move of the player's, which goes first
                self.waiting.append((path, action, move))
            except Exception as e:
                log.exception("expanding %s failed", self.key)
                _send({"type": "error", "error": f"Could not expand: {e}", "action": action})
            else:
                for at, text in written:
                    explore.set_comment(copy, at, text)
                # What is added by itself is not worth asking about: it comes back the next time.
                if action != "auto" and str(copy) != str(self.game):
                    self.dirty = True
                self.game = copy
                reply = {"type": "game", "pgn": str(self.game), "dirty": self.dirty}
                if action == "move":  # the rest arrives behind the player's back and moves nothing
                    reply["path"] = here = shown
                _send(reply)
            self._next(here)

        mw.taskman.run_in_background(work, done, uses_collection=False)

    def _next(self, here: list[str]) -> None:
        """Go on with what waits: the player's moves first, and what the card adds by itself last, only for the position
        it is `here` at. The card asks for the others again when it comes to them."""
        self.waiting.sort(key=lambda w: {"move": 0, "auto": 2}.get(w[1], 1))
        while self.waiting:
            path, action, move = self.waiting.pop(0)
            if action != "auto" or path == here:
                return self.add(path, action, move)
            _send({"type": "skipped", "path": path})

    def comment(self, path: list[str], text: str) -> None:
        explore.set_comment(self.game, path, text)
        if self.busy:  # the game is about to be replaced by the one being worked on, which gets it too
            self.written.append((path, text))
        self.dirty = True
        _send({"type": "game", "pgn": str(self.game), "dirty": True})

    def _replied(self, generation: int, moves: list) -> None:
        def on_main() -> None:
            if _session is self and generation == self.generation:
                _send({"type": "replies", "path": self.path, "moves": moves})

        mw.taskman.run_on_main(on_main)

    def _threatened(self, generation: int, moves: list) -> None:
        def on_main() -> None:
            if _session is self and generation == self.generation:
                _send({"type": "threats", "path": self.path, "moves": moves})

        mw.taskman.run_on_main(on_main)

    def _deepened(self, board: Any, depth: int, evals: dict, policy: list) -> None:
        """A deeper search of another position of the game: its moves get the new evaluations."""

        def on_main() -> None:
            if _session is not self or self.busy:
                return
            epd = board.epd()
            nodes = [self.game]
            while nodes:
                node = nodes.pop()
                nodes.extend(node.variations)
                there = node.board()
                if node.variations and there.epd() == epd:
                    judged = explore.judge(there, evals, policy)
                    self._refresh(node, evals, judged, depth)
            self._tell()

        mw.taskman.run_on_main(on_main)

    def _report(
        self, generation: int, depth: int, evals: dict, policy: list, wdl: float | None, deepening: int
    ) -> None:
        def on_main() -> None:
            if _session is not self or generation != self.generation or self.busy:
                return
            node = explore.find(self.game, self.path)
            judged = explore.judge(node.board(), evals, policy)
            self._refresh(node, evals, judged, depth)
            _send(
                {
                    "type": "live",
                    "path": self.path,
                    "depth": depth,
                    "moves": judged,
                    "wdl": wdl,
                    "deepening": deepening,
                    "pgn": str(self.game),
                }
            )
            self._tell()

        mw.taskman.run_on_main(on_main)

    def _refresh(self, node: Any, evals: dict, judged: list, depth: int) -> None:
        explore.refresh(node, evals, judged, explore.in_game(node), depth, floor=self.opts.depth, held=self.held)

    def _tell(self) -> None:
        """Say once that the card on screen is about to go. Not before the player leaves it: a deeper search may
        still take it back, and they may be writing a comment."""
        card = mw.reviewer.card
        if self.told or card is None or card.nid != self.nid:
            return
        found = self.held.settled().get(card.ord + 1)
        if found:
            self.told = True
            tooltip(
                f"At depth {found[0]}, the move of this card holds. Unless a deeper search takes that back, "
                "the card is removed when you leave it.",
                period=5000,
            )

    def clear(self) -> bool:
        """Main thread, on leaving the back: the mistakes that a deeper search found to hold lose their mark in the
        saved game, and their cards go. Returns whether the reviewer's card is one of them."""
        held = self.held.settled()
        if not held:
            return False
        try:
            retired = self._retire(held)
        except Exception as e:
            log.exception("%s: a mistake that holds could not be cleared", self.key)
            tooltip(f"Could not remove the card of a move that holds: {html.escape(str(e))}")
            return False
        log.info("%s: ply → (depth, mark) that hold: %s; cards removed: %s", self.key, held, retired.cards)
        n = len(retired.cards)
        card = mw.reviewer.card
        here = card is not None and card.id in retired.cards
        if here:
            tooltip("The move of this card turned out to hold: the card is removed.", period=5000)
        elif n:
            others = "Another mistake of that game holds" if n == 1 else f"{n} other mistakes of that game hold"
            tooltip(f"{others}: {'its card is' if n == 1 else 'their cards are'} removed.")
        if not here and card is not None and card.nid == self.nid:
            card.load()
        return here

    def _retire(self, held: dict[int, tuple[int, int]]) -> kc.Retired:
        """The saved game is otherwise left as it is, and only the cards of marks it has go, or the next sync would
        bring them back."""
        saved = _read(self.file.read_text(encoding="utf-8-sig") if self.file else _field_text(self.note()["PGN"]))
        at = {n.ply(): n for n in saved.mainline()}
        plies = []
        for move in self.game.mainline():
            there = at.get(move.ply())
            if move.ply() not in held or there is None or there.move != move.move or not there.nags & nags.BAD:
                continue
            explore.clear(there, move, *held[move.ply()])
            plies.append(move.ply())
        if not plies:
            return kc.Retired(changes=OpChanges(), cards=[])
        text = str(saved) + "\n"
        if self.file:
            _write(self.file, text)
        retired = kc.retire(mw.col, self.nid, text, plies, filed=self.file is not None)
        mw.update_undo_actions()
        gui_hooks.operation_did_execute(retired.changes, mw.reviewer)  # the browser, the sync button; not the reviewer
        return retired

    def note(self) -> Any:
        return mw.col.get_note(self.nid)

    def save(self) -> None:
        text = str(self.game) + "\n"
        if self.file:
            _write(self.file, text)
        note = self.note()
        note["PGN"] = kc.pgn_field(text)
        # Not as a CollectionOp: the reviewer would answer the change by going back to the front.
        mw.col.update_note(note)
        card = mw.reviewer.card
        if card is not None and card.nid == self.nid:
            card.load()
        self.dirty = False
        tooltip("Analysis saved")


def _write(path: Path, text: str) -> None:
    tmp = path.with_suffix(".pgn.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _read(text: str) -> Any:
    game = v_pgn.read_game(io.StringIO(text))
    if game is None:
        raise ValueError("the PGN could not be read")
    return game


_session: Session | None = None


def _quit() -> None:
    """The reviewer is closing, or the profile."""
    _leave()
    shared.close()


def _leave() -> bool:
    """The back is going away: stop the engines, offer to save what was done on it, and remove the cards of mistakes
    that turned out to hold. Returns whether the reviewer's card is one of those."""
    global _session
    session, _session = _session, None
    if session is None:
        return False
    session.grower.stop()
    session.live.close()
    session.judge.close()
    question = "Save the moves and comments you added to this game?"
    if session.dirty and mw.col is not None and askUser(question, title="Knightly Review"):
        session.save()
    return mw.col is not None and session.clear()


_grade: tuple[int, int] | None = None  # (card id, the ease the front's tries earned)


def _default_ease(reviewer: Any, original: Callable[[Any], int]) -> int:
    """The answer button Anki preselects: what the tries on the front earned, Again without any."""
    card = reviewer.card
    if not _ours(card):
        return original(reviewer)
    ease = _grade[1] if _grade is not None and _grade[0] == card.id else 1
    return min(ease, mw.col.sched.answerButtons(card))


def _forget_grade(_card: Any) -> None:
    global _grade
    _grade = None


_keys_there = False  # whether a control of the card that wants the space bar has the focus


def _forget_keys(_card: Any) -> None:
    global _keys_there
    _keys_there = False


def _on_shortcuts(state: str, shortcuts: list[tuple[Any, Callable]]) -> None:
    """The space bar works a control of the card that has the focus, instead of answering the card."""

    def shared(original: Callable) -> Callable:
        def pressed() -> None:
            if _keys_there and _ours(mw.reviewer.card):
                mw.reviewer.web.eval("document.activeElement.click()")
            else:
                original()

        return pressed

    if state == "review":
        shortcuts[:] = [(key, shared(do) if key == " " else do) for key, do in shortcuts]


def _shows_threats() -> bool:
    return "threats" in str((mw.pm.profile or {}).get(ARROWS, "")).split()


def _refuse(request: dict[str, Any], error: str) -> None:
    """Tell the card why. A game being played waits for the answer to its own request, and shows no other errors."""
    if request.get("op") == "assess":
        _send({"type": "assessed", "id": request["id"], "error": error})
    else:
        _send({"type": "error", "error": error, "action": request.get("action")})


def _find_from(card: Any, path: list[str], move: str) -> None:
    """Tell the front from which rating Maia-3 expects `move`, for a game annotated before that was kept. The front
    waits for an answer, so it gets one without Maia-3 too."""
    opts = settings.options()
    if not opts.maia_model:
        return _send({"type": "from", "move": move, "from": reach.NOTHING})
    note = card.note()
    source, text = note["Key"].split("-", 1)[0], _field_text(note["PGN"])

    def work() -> int:
        maia = walk.open_maia(opts)
        try:
            return explore.found_from(_read(text), source, path, move, maia)
        finally:
            maia.close()

    def done(future: Any) -> None:
        try:
            rating = future.result()
        except Exception:
            log.exception("Maia-3 could not say who finds %s", move)
            rating = reach.NOTHING
        if mw.reviewer.card is not None and mw.reviewer.card.id == card.id:
            _send({"type": "from", "move": move, "from": rating})

    mw.taskman.run_in_background(work, done, uses_collection=False)


def _handle(request: dict[str, Any]) -> None:
    global _session, _grade, _keys_there
    card = mw.reviewer.card
    if not _ours(card):
        return
    if request["op"] == "grade":
        if request.get("ease") in (1, 2, 3, 4):
            _grade = (card.id, request["ease"])
        return
    if request["op"] == "arrows":
        mw.pm.profile[ARROWS] = str(request.get("shown", ""))
        if _session is not None and _session.nid == card.nid:
            _session.show_threats(_shows_threats())
        return
    if request["op"] == "keys":
        _keys_there = bool(request.get("here"))
        return
    if request["op"] == "effects":
        mw.pm.profile[EFFECTS] = str(request.get("chosen", ""))
        return
    if request["op"] == "from":
        return _find_from(card, request["path"], request["move"])
    if mw.reviewer.state != "answer":
        return
    opts = settings.options()
    ready = opts.stockfish_path and opts.maia_model
    if not ready and request["op"] not in ("comment", "save"):  # these need no engine
        return _refuse(request, "Set up Stockfish and Maia-3 in Tools → Knightly Review → Settings.")
    if _session is None or _session.nid != card.nid:
        _leave()
        _session = Session(card.note(), opts, mine=card.ord % 2 == 0)  # the cloze number is the mistake's ply
    elif ready:  # they may have been set up, or corrected, since the card was opened; its engines share these options
        _session.opts.stockfish_path, _session.opts.maia_model = opts.stockfish_path, opts.maia_model
    op, path = request["op"], request.get("path", [])
    if op == "open":
        _session.open(path)
    elif op == "add":
        _session.add(path, request["action"], request.get("move", ""))
    elif op == "comment":
        _session.comment(path, request["text"])
    elif op == "pause":  # a game is being played on the card, and gets the machine to itself
        _session.live.pause()
    elif op == "assess":
        _session.assess(request["id"], path, request["moves"])
    elif op == "save":
        _session.save()
        _send({"type": "game", "pgn": str(_session.game), "dirty": False})


def _on_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith(PREFIX) or not isinstance(context, Reviewer):
        return handled
    request = json.loads(message[len(PREFIX) :])
    try:
        _handle(request)
    except Exception as e:
        log.exception("a request from the card failed")
        _refuse(request, str(e) or type(e).__name__)
    return (True, None)


def _on_card_html(text: str, card: Any, kind: str) -> str:
    if kind.startswith("review") and _ours(card):
        kept = ""
        for key, name in ((ARROWS, "KnightlyArrows"), (EFFECTS, "KnightlyEffects")):
            value = (mw.pm.profile or {}).get(key)
            if value is not None:
                kept += f" window.{name} = {json.dumps(value)};".replace("<", "\\u003c")
        return f"<script>window.KnightlyDesktop = true;{kept}</script>" + text
    return text


def _on_answer(proceed: tuple[bool, Any], reviewer: Any, card: Any) -> tuple[bool, Any]:
    if not _leave():
        return proceed
    _next()  # the card is gone: there is nothing to answer
    return (False, proceed[1])


def _on_question(_card: Any) -> None:
    if _leave():
        _next()


def _next() -> None:
    mw.reviewer.card = None  # not the previous card either
    mw.reviewer.nextCard()


def setup() -> None:
    gui_hooks.webview_did_receive_js_message.append(_on_message)
    gui_hooks.card_will_show.append(_on_card_html)
    gui_hooks.reviewer_will_answer_card.append(_on_answer)
    gui_hooks.reviewer_did_show_question.append(_on_question)
    gui_hooks.reviewer_will_end.append(_quit)
    gui_hooks.reviewer_did_show_question.append(_forget_grade)
    gui_hooks.reviewer_did_show_question.append(_forget_keys)
    gui_hooks.reviewer_did_show_answer.append(_forget_keys)
    gui_hooks.state_shortcuts_will_change.append(_on_shortcuts)
    original = Reviewer._defaultEase
    Reviewer._defaultEase = lambda self: _default_ease(self, original)
    gui_hooks.profile_will_close.append(_quit)
