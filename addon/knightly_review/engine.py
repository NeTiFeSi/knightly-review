"""The add-on's one Stockfish. The live analysis, the judging of moves played on a card, the growing of a game and the
annotation take turns on it, so there is never more than one process. Only the core, no Qt."""

from __future__ import annotations

import contextlib
import threading
from collections import deque
from collections.abc import Callable, Iterator
from typing import Any

from .vendor.knightly import http, walk
from .vendor.knightly.engine.search import SECONDS


class SharedEngine:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._busy = False
        self._waiting: deque[object] = deque()  # short uses queued for it, which get it in that order
        self._interrupt: Callable[[], None] | None = None  # of the long use that has it now
        self._engine: Any = None
        self._made: tuple | None = None  # the settings it was opened with

    @contextlib.contextmanager
    def _turn(self, interrupt: Callable[[], None] | None) -> Iterator[None]:
        with self._cond:
            if interrupt is None:
                me = object()
                self._waiting.append(me)
                try:
                    if self._interrupt is not None:
                        self._interrupt()
                    self._cond.wait_for(lambda: not self._busy and self._waiting[0] is me)
                finally:  # left in the queue, it would block every later use
                    self._waiting.remove(me)
                    self._cond.notify_all()
            else:
                self._cond.wait_for(lambda: not self._busy and not self._waiting)
            self._busy, self._interrupt = True, interrupt
        try:
            yield
        finally:
            with self._cond:
                self._busy, self._interrupt = False, None
                self._cond.notify_all()

    @contextlib.contextmanager
    def use(
        self, opts: Any, interrupt: Callable[[], None] | None = None, wanted: Callable[[], bool] = lambda: True
    ) -> Iterator[Any]:
        """The engine, opened if it is not, for as long as the block runs. A long use gives `interrupt`: it waits for
        every other one, and is called, from another thread, when one comes; it should then leave the block soon.
        `wanted` is asked once it is this one's turn: if not, `http.Cancelled` is raised and no process is started.
        Whoever may still be waiting when `close` is called must give it, or it would start one nothing closes."""
        with self._turn(interrupt):
            if not wanted():
                raise http.Cancelled()
            made = (opts.stockfish_path, opts.engine_threads(), opts.hash_mb)
            if self._made != made or not self._alive():
                self._quit()
            if self._engine is None:
                self._engine, self._made = walk.open_engine(opts), made
            try:
                yield self._engine
            except BaseException:  # it may have died: the next use starts afresh
                self._quit()
                raise

    def _alive(self) -> bool:
        """The system may have killed the process while nobody used it."""
        if self._engine is None:
            return False
        with contextlib.suppress(Exception):
            self._engine.ping()
            return True
        return False

    def _quit(self) -> None:
        engine, self._engine, self._made = self._engine, None, None
        if engine is None:
            return
        try:
            with contextlib.suppress(Exception):  # it may be dead already
                engine.quit()  # waits for the process to exit, so the next one never runs beside it
        finally:
            engine.close()

    def close(self) -> None:
        """Stop the process, once it is free. Does not wait; the next use opens it again."""

        def work() -> None:
            with self._turn(None):
                self._quit()

        threading.Thread(target=work, name="knightly-close", daemon=True).start()

    def per_search(self, opts: Any, cancel: threading.Event) -> PerSearch:
        return PerSearch(self, opts, cancel)


class PerSearch:
    """The shared engine for the annotator: taken for one search at a time, so that others get theirs in between.
    Once `cancel` is set, a search raises `http.Cancelled`."""

    def __init__(self, shared: SharedEngine, opts: Any, cancel: threading.Event) -> None:
        self.shared, self.opts, self.cancel = shared, opts, cancel
        self._lock = threading.Lock()
        self._search: Any = None

    def analyse(self, board: Any, limit: Any, *, multipv: int, root_moves: Any = None) -> Any:
        with self.shared.use(self.opts, wanted=lambda: not self.cancel.is_set()) as engine:
            with self._lock:
                running = self._search = engine.analysis(board, limit, multipv=multipv, root_moves=root_moves)
                if self.cancel.is_set():
                    running.stop()
            # A search that hangs beyond its own limit: closing the engine makes `wait` raise.
            hung = threading.Timer((limit.time or SECONDS) + 10, engine.close)
            hung.daemon = True
            hung.start()
            try:
                with running:
                    running.wait()
                    found = running.multipv
            finally:
                hung.cancel()
                with self._lock:
                    self._search = None
        if self.cancel.is_set():  # it may have been cut short
            raise http.Cancelled()
        return found

    def stop(self) -> None:
        """Set `cancel` and end the search that is running."""
        self.cancel.set()
        with self._lock:
            if self._search is not None:
                with contextlib.suppress(Exception):  # the engine may be dead
                    self._search.stop()

    def close(self) -> None:
        """Nothing: the engine is not this one's to close."""


shared = SharedEngine()
