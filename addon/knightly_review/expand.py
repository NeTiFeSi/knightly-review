"""Stockfish and Maia-3 behind the back of a card.

While the back is shown, a `Session` holds the card's game in memory. Stockfish analyses the position the card is at
and the results go to the card as they deepen; moves and comments the player adds grow the game. Nothing is written
until the player saves, from the card or when asked on leaving it.
"""

from __future__ import annotations

import contextlib
import html
import io
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from aqt import gui_hooks, mw
from aqt.reviewer import Reviewer
from aqt.utils import askUser, tooltip

from . import collection as kc
from . import play, settings
from .vendor.chess import engine as v_engine
from .vendor.chess import pgn as v_pgn
from .vendor.knightly import database, explore, moveinfo, pgnfiles, walk
from .vendor.knightly.engine.discover import popen_kwargs

log = logging.getLogger(__name__)

PREFIX = "knightly:"
MAX_DEPTH = 30
PUSH_EVERY = 0.4  # seconds between two updates of the card


def _ours(card: Any) -> bool:
    return card is not None and card.note_type()["name"] == kc.MODEL


def _field_text(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", re.sub(r"<br\s*/?>", "\n", value)))


def _send(data: dict[str, Any]) -> None:
    if mw.reviewer and mw.reviewer.web:
        mw.reviewer.web.eval(f"window.KnightlyGame && window.KnightlyGame.message({json.dumps(data)})")


class Live:
    """One thread with its own Stockfish and Maia-3, analysing whichever position was asked for last."""

    def __init__(self, opts: Any, ratings: dict, report: Callable[..., None]):
        self.opts, self.ratings, self.report = opts, ratings, report
        self._cond = threading.Condition()
        self._target: tuple[int, Any] | None = None
        self._generation = 0
        self._search: Any = None
        self._closed = False
        threading.Thread(target=self._run, name="knightly-live", daemon=True).start()

    def look(self, board: Any) -> int:
        with self._cond:
            self._generation += 1
            self._target = (self._generation, board)
            if self._search is not None:
                self._search.stop()
            self._cond.notify()
            return self._generation

    def close(self) -> None:
        with self._cond:
            self._closed = True
            if self._search is not None:
                self._search.stop()
            self._cond.notify()

    def _run(self) -> None:
        engine = None
        try:
            engine = v_engine.SimpleEngine.popen_uci(self.opts.stockfish_path, **popen_kwargs())
            wanted = {"Threads": self.opts.engine_threads(), "Hash": self.opts.hash_mb}
            engine.configure({k: v for k, v in wanted.items() if k in engine.options})
            maia = walk.open_maia(self.opts)
            while True:
                with self._cond:
                    while self._target is None and not self._closed:
                        self._cond.wait()
                    if self._closed:
                        return
                    (generation, board), self._target = self._target, None
                self._analyse(engine, maia, generation, board)
        except Exception as e:
            log.exception("the live analysis failed")
            message = f"Stockfish or Maia-3 stopped: {e}"
            mw.taskman.run_on_main(lambda: _send({"type": "error", "error": message}))
        finally:
            if engine is not None:
                engine.close()

    def _analyse(self, engine: Any, maia: Any, generation: int, board: Any) -> None:
        wdl = moveinfo.outcome(board, maia, self.ratings)
        if board.is_game_over():
            return
        me = board.turn
        policy = maia.policy(board, self.ratings[me], self.ratings[not me])

        @contextlib.contextmanager
        def search(lines: int) -> Iterator[Any]:
            with self._cond:
                if generation != self._generation or self._closed:
                    running = None
                else:
                    limit = v_engine.Limit(depth=MAX_DEPTH)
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

        sent, latest = 0.0, None
        for depth, evals in explore.live_lines(board, search):
            latest = (depth, evals)
            if time.monotonic() - sent >= PUSH_EVERY:
                self.report(generation, depth, evals, policy, wdl)
                sent, latest = time.monotonic(), None
        if latest:
            self.report(generation, *latest, policy, wdl)


_index: tuple[Any, Any] | None = None  # (what it was built from, the index)
_index_lock = threading.Lock()


def forget_database() -> None:
    """The games changed in a way the index's stamp may not show."""
    global _index
    with _index_lock:
        _index = None


def _database(opts: Any) -> Any:
    """Your games by position, built again only when the games changed."""
    global _index
    cache = settings.CACHE_PATH
    files = pgnfiles.existing(Path(opts.pgn_dir).expanduser())
    stamp = (opts.pgn_dir, frozenset(files), cache.stat().st_mtime if cache.exists() else 0, repr(opts.accounts))
    with _index_lock:
        if _index is None or _index[0] != stamp:
            _index = (stamp, database.build(opts, cache))
        return _index[1]


class Session:
    def __init__(self, note: Any, opts: Any):
        self.opts = opts
        self.nid, self.key = note.id, note["Key"]
        self.source = self.key.split("-", 1)[0]
        self.file = pgnfiles.existing(Path(opts.pgn_dir).expanduser()).get(self.key)
        text = self.file.read_text(encoding="utf-8-sig") if self.file else _field_text(note["PGN"])
        self.game = _read(text)
        self.dirty = False
        self.busy = False
        self.waiting: list[tuple[list[str], str, str]] = []
        self.path: list[str] = []
        self.generation = -1
        self.live = Live(opts, explore.game_ratings(self.game.headers, self.source), self._report)

    def open(self, path: list[str]) -> None:
        node = explore.find(self.game, path)
        self.path = path
        board = node.board()
        self.generation = self.live.look(board)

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

    def add(self, path: list[str], action: str, move: str) -> None:
        if self.busy:
            self.waiting.append((path, action, move))
            return
        copy = _read(str(self.game))
        self.busy = True

        def work() -> list[str]:
            return explore.expand(copy, self.source, path, action, move, self.opts)

        def done(future: Any) -> None:
            self.busy = False
            if _session is not self:
                return
            try:
                shown = future.result()
            except Exception as e:
                log.exception("expanding %s failed", self.key)
                _send({"type": "error", "error": f"Could not expand: {e}"})
            else:
                # What is added by itself is not worth asking about: it comes back the next time.
                if action != "auto" and str(copy) != str(self.game):
                    self.dirty = True
                self.game = copy
                reply = {"type": "game", "pgn": str(self.game), "dirty": self.dirty}
                if action == "move":  # the rest arrives behind the player's back and moves nothing
                    reply["path"] = shown
                _send(reply)
            while self.waiting and not self.busy:
                path_, action_, move_ = self.waiting.pop(0)
                if action_ == "comment":
                    self.comment(path_, move_)
                else:
                    self.add(path_, action_, move_)

        mw.taskman.run_in_background(work, done, uses_collection=False)

    def comment(self, path: list[str], text: str) -> None:
        if self.busy:  # the game is about to be replaced by the one being worked on
            self.waiting.append((path, "comment", text))
            return
        explore.set_comment(self.game, path, text)
        self.dirty = True
        _send({"type": "game", "pgn": str(self.game), "dirty": True})

    def _report(self, generation: int, depth: int, evals: dict, policy: list, wdl: float | None) -> None:
        def on_main() -> None:
            if _session is not self or generation != self.generation or self.busy:
                return
            node = explore.find(self.game, self.path)
            judged = explore.judge(node.board(), evals, policy)
            explore.refresh(node, evals, judged, mainline=node.is_mainline(), depth=depth, floor=self.opts.depth)
            _send(
                {
                    "type": "live",
                    "path": self.path,
                    "depth": depth,
                    "moves": judged,
                    "wdl": wdl,
                    "pgn": str(self.game),
                }
            )

        mw.taskman.run_on_main(on_main)

    def save(self) -> None:
        text = str(self.game) + "\n"
        if self.file:
            tmp = self.file.with_suffix(".pgn.tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.file)
        note = mw.col.get_note(self.nid)
        note["PGN"] = kc.pgn_field(text)
        # Not as a CollectionOp: the reviewer would answer the change by going back to the front.
        mw.col.update_note(note)
        card = mw.reviewer.card
        if card is not None and card.nid == self.nid:
            card.load()
        self.dirty = False
        tooltip("Analysis saved")


def _read(text: str) -> Any:
    game = v_pgn.read_game(io.StringIO(text))
    if game is None:
        raise ValueError("the PGN could not be read")
    return game


_session: Session | None = None


def _leave() -> None:
    """The back is going away: offer to save what was done on it, and stop the engines."""
    global _session
    session, _session = _session, None
    if session is None:
        return
    session.live.close()
    question = "Save the moves and comments you added to this game?"
    if session.dirty and mw.col is not None and askUser(question, title="Knightly Review"):
        session.save()


def _handle(request: dict[str, Any]) -> None:
    global _session
    card = mw.reviewer.card
    if not _ours(card) or mw.reviewer.state != "answer":
        return
    opts = settings.options()
    if not (opts.stockfish_path and opts.maia_model):
        return _send({"type": "error", "error": "Set up Stockfish and Maia-3 in Tools → Knightly Review → Settings."})
    if _session is None or _session.nid != card.nid:
        _leave()
        _session = Session(card.note(), opts)
    op, path = request["op"], request.get("path", [])
    if op == "open":
        _session.open(path)
    elif op == "add":
        _session.add(path, request["action"], request.get("move", ""))
    elif op == "comment":
        _session.comment(path, request["text"])
    elif op == "play":
        play.start(_session.game, _session.source, path, request["color"], opts)
    elif op == "save":
        _session.save()
        _send({"type": "game", "pgn": str(_session.game), "dirty": False})


def _on_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith(PREFIX) or not isinstance(context, Reviewer):
        return handled
    try:
        _handle(json.loads(message[len(PREFIX) :]))
    except Exception as e:
        log.exception("a request from the card failed")
        _send({"type": "error", "error": str(e)})
    return (True, None)


def _on_card_html(text: str, card: Any, kind: str) -> str:
    if kind.startswith("review") and _ours(card):
        return "<script>window.KnightlyDesktop = true;</script>" + text
    return text


def _on_answer(proceed: tuple[bool, Any], reviewer: Any, card: Any) -> tuple[bool, Any]:
    _leave()
    return proceed


def setup() -> None:
    play.setup()
    gui_hooks.webview_did_receive_js_message.append(_on_message)
    gui_hooks.card_will_show.append(_on_card_html)
    gui_hooks.reviewer_will_answer_card.append(_on_answer)
    gui_hooks.reviewer_did_show_question.append(lambda _card: _leave())
    gui_hooks.reviewer_will_end.append(_leave)
    gui_hooks.profile_will_close.append(_leave)
