"""The "play from here" window: a position of the card's game, played out against Maia-3."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Sequence
from typing import Any

from aqt import gui_hooks, mw
from aqt.qt import QDialog, Qt, QTimer, QVBoxLayout
from aqt.webview import AnkiWebView

from . import collection as kc
from . import settings
from .runner import updater
from .vendor import chess
from .vendor.knightly import play, walk
from .vendor.knightly.cache import SqliteCache

log = logging.getLogger(__name__)

PREFIX = "knightly-play:"


class PlayWindow(QDialog):
    def __init__(self, match: Any, opts: Any, on_close: Callable[[], None]):
        super().__init__(mw)
        self.match, self.opts, self.on_close = match, opts, on_close
        self.maia: Any = None
        self.thinking = False
        self.saved = False
        self.error = ""
        self.closed = False
        self.setWindowTitle(f"Play against Maia-3 ({match.rating})")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(560, 660)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.web = AnkiWebView(self)
        layout.addWidget(self.web)
        self.web.set_bridge_command(self._on_message, self)
        bundle = (kc.CARD_DIR / kc.BUNDLE).read_text(encoding="utf-8")
        self.web.stdHtml(f'<div id="kr-play"></div><script>{bundle}\nKnightlyGame.play();</script>', context=self)
        self.finished.connect(self._closing)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(200)
        self.show()

    def _tick(self) -> None:
        if self.match.tick(time.monotonic()):
            self._draw()

    def _closing(self) -> None:
        global _window
        self.closed = True
        self.web.cleanup()
        if _window is self:
            _window = None
        self.on_close()

    def _draw(self) -> None:
        board = self.match.board
        last = board.peek().uci() if board.move_stack else ""
        state = {
            "fen": board.fen(),
            "turn": "white" if board.turn else "black",
            "check": board.is_check(),
            "mine": "white" if self.match.mine else "black",
            "rating": self.match.rating,
            "last": last,
            "over": self.match.said(),
            "saved": self.saved,
            "clocks": None,
        }
        now = time.monotonic()
        if self.match.left is not None:
            state["clocks"] = {
                "white": self.match.remaining(chess.WHITE, now),
                "black": self.match.remaining(chess.BLACK, now),
                "running": self.match.since is not None and not state["over"],
            }
        if self.error:
            state["error"] = self.error
        self.web.eval(f"KnightlyGame.play({json.dumps(state)})")

    def _reply(self) -> None:
        if self.thinking or self.match.outcome() or self.match.board.turn == self.match.mine:
            return
        self.thinking = True
        match = self.match

        def work() -> None:
            start = time.monotonic()
            if self.maia is None:
                self.maia = walk.open_maia(self.opts)
            time.sleep(max(0.0, match.thinking_time(start) - (time.monotonic() - start)))
            match.reply(self.maia, now=time.monotonic)

        def done(future: Any) -> None:
            self.thinking = False
            if self.closed:
                return
            try:
                future.result()
            except Exception as e:
                log.exception("Maia-3 could not move")
                self.error = f"Maia-3 could not move: {e}"
            self._draw()

        mw.taskman.run_in_background(work, done, uses_collection=False)

    def _save(self) -> None:
        if self.saved:
            return
        try:
            game = self.match.game(self.opts)
            settings.USER_FILES.mkdir(exist_ok=True)
            cache = SqliteCache(settings.CACHE_PATH)
            try:
                cache.put_games([game])
            finally:
                cache.close()
        except Exception as e:
            log.exception("the game could not be saved")
            self.error = f"The game could not be saved: {e}"
            return
        self.saved, self.error = True, ""
        from . import expand

        expand.forget_database()
        # A run that is going has its list of games already; this one is annotated by the next.
        updater.start(manual=False)

    def _on_message(self, message: str) -> None:
        if not message.startswith(PREFIX) or self.closed:
            return
        request = json.loads(message[len(PREFIX) :])
        op = request.get("op")
        if op == "close":
            QTimer.singleShot(0, self.close)
            return
        if op == "move":
            try:
                self.match.move(request["uci"], time.monotonic())
            except ValueError:
                log.warning("an illegal move from the board: %s", request.get("uci"))
        elif op == "resign":
            self.match.resign()
        elif op == "save":
            self._save()
        elif op == "ready":
            self.match.start_clock(time.monotonic())
        self._draw()
        self._reply()


_window: PlayWindow | None = None


def start(
    game: Any, kind: str, path: Sequence[str], color: str, opts: Any, on_close: Callable[[], None] = lambda: None
) -> None:
    global _window
    match = play.Match(game, kind, path, chess.WHITE if color == "white" else chess.BLACK)
    close()
    _window = PlayWindow(match, opts, on_close)


def close() -> None:
    if _window is not None:
        _window.close()


def setup() -> None:
    gui_hooks.profile_will_close.append(close)
