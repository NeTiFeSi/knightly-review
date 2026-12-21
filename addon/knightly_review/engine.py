"""The add-on's one Stockfish. The live analysis, the judging of moves played on a card, the growing of a game and the
annotation take turns on it, so there is never more than one process. Only the core, no Qt."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Iterator
from typing import Any

from .vendor.knightly import walk


class SharedEngine:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._busy = False
        self._waiting = 0  # short uses queued for it
        self._interrupt: Callable[[], None] | None = None  # of the long use that has it now
        self._engine: Any = None
        self._made: tuple | None = None  # the settings it was opened with

    @contextlib.contextmanager
    def _turn(self, interrupt: Callable[[], None] | None) -> Iterator[None]:
        with self._cond:
            if interrupt is None:
                self._waiting += 1
                if self._interrupt is not None:
                    self._interrupt()
                self._cond.wait_for(lambda: not self._busy)
                self._waiting -= 1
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
    def use(self, opts: Any, interrupt: Callable[[], None] | None = None) -> Iterator[Any]:
        """The engine, opened if it is not, for as long as the block runs. A long use gives `interrupt`: it waits for
        every other one, and is called, from another thread, when one comes; it should then leave the block soon."""
        with self._turn(interrupt):
            made = (opts.stockfish_path, opts.engine_threads(), opts.hash_mb)
            if self._made != made:
                self._quit()
            if self._engine is None:
                self._engine, self._made = walk.open_engine(opts), made
            try:
                yield self._engine
            except BaseException:  # it may have died: the next use starts afresh
                self._quit()
                raise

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

    def per_search(self, opts: Any) -> PerSearch:
        return PerSearch(self, opts)


class PerSearch:
    """The shared engine for the annotator: taken for one search at a time, so that others get theirs in between."""

    def __init__(self, shared: SharedEngine, opts: Any) -> None:
        self.shared, self.opts = shared, opts

    def analyse(self, *args: Any, **kwargs: Any) -> Any:
        with self.shared.use(self.opts) as engine:
            return engine.analyse(*args, **kwargs)

    def close(self) -> None:
        """Nothing: the engine is not this one's to close."""


shared = SharedEngine()
