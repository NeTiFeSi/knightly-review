"""The watchdog that stops a search Stockfish has gone silent in (Stockfish 19's loop, official-stockfish#7156)."""

import threading
import time
import unittest
from unittest import mock

import chess
import test_core
from helpers import sf_info
from knightly.engine import analyse
from knightly.engine.analyse import Watchdog
from test_core import tmpcache


class Silent:
    """An analysis that sends `infos`, then goes silent until it is stopped (and then ends, as Stockfish does)."""

    def __init__(self, infos=(), pause=None):
        self.infos, self.pause = list(infos), pause
        self.stopped = threading.Event()
        self.seen: list = []

    @property
    def multipv(self):
        return self.seen[-1:]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.stop()

    def __iter__(self):
        for i in self.infos:
            if self.pause:
                time.sleep(self.pause)
            self.seen.append(i)
            yield i
        self.stopped.wait(5)

    def stop(self):
        self.stopped.set()


class WatchdogTest(unittest.TestCase):
    def test_a_silent_search_is_stopped(self):
        a = Silent([sf_info(1)])
        t0 = time.monotonic()
        with Watchdog(a, seconds=0.2) as dog:
            for _ in a:
                dog.beat()
        self.assertTrue(dog.fired)
        self.assertLess(time.monotonic() - t0, 2)

    def test_a_search_that_keeps_talking_is_left_alone(self):
        a = Silent([sf_info(d) for d in range(1, 8)], pause=0.1)
        with Watchdog(a, seconds=0.3) as dog:
            for i in a:
                dog.beat()
                if i["depth"] == 7:
                    break
        self.assertFalse(dog.fired)
        self.assertFalse(a.stopped.is_set())

    def test_it_stops_watching_after_the_search(self):
        a = Silent()
        with Watchdog(a, seconds=0.2):
            pass
        time.sleep(0.5)
        self.assertFalse(a.stopped.is_set())


class EngineWatchdogTest(unittest.TestCase):
    """Both kinds of search the engine runs end when Stockfish goes silent."""

    def engine(self, analysis):
        from knightly.config import Config
        from knightly.engine.analyse import Engine

        class Proc:
            def analysis(self, board, limit, multipv, root_moves=None):
                return analysis

        eng = Engine(Config(), tmpcache(self))
        eng.pool.inject(Proc())
        return eng

    def test_the_annotation_search(self):
        mpv = test_core.AnalyserTest.mpv
        a = Silent([mpv(1, 1, "e2e4", 300), mpv(1, 2, "d2d4", 290)])
        with mock.patch.object(analyse, "SILENCE_SECONDS", 0.2):
            ev = self.engine(a).annotate(chess.Board())
        self.assertEqual((ev["depth"], ev["why"]), (1, "silent"))

    def test_the_full_search(self):
        a = Silent([sf_info(5, move="e2e4")])
        with mock.patch.object(analyse, "SILENCE_SECONDS", 0.2):
            ev = self.engine(a).evaluate(chess.Board())
        self.assertEqual(ev.depth, 5)  # the depth reached, searched again next time


class ClearHashTest(unittest.TestCase):
    """The hash is cleared before each full search (it sets off most of Stockfish 19's loops), not before the
    annotation's searches."""

    def engine(self, analysis, calls):
        from knightly.config import Config
        from knightly.engine.analyse import Engine

        class Proc:
            def __init__(self):
                self.options = {analyse.CLEAR_OPTION: object()}

            def configure(self, opts):
                calls.append(("configure", opts))

            def analysis(self, board, limit, multipv, root_moves=None):
                calls.append(("analysis", multipv))
                return analysis

        eng = Engine(Config(), tmpcache(self))
        eng.pool.inject(Proc())
        return eng

    def test_before_each_full_search(self):
        calls: list = []
        eng = self.engine(Silent([sf_info(13, move="e2e4")]), calls)
        with mock.patch.object(analyse, "SILENCE_SECONDS", 0.2):
            eng.evaluate(chess.Board())
        self.assertEqual(calls[0], ("configure", {analyse.CLEAR_OPTION: None}))
        self.assertEqual(calls[1][0], "analysis")

    def test_not_before_the_annotation(self):
        calls: list = []
        mpv = test_core.AnalyserTest.mpv
        eng = self.engine(Silent([mpv(1, 1, "e2e4", 300), mpv(1, 2, "d2d4", 290)]), calls)
        with mock.patch.object(analyse, "SILENCE_SECONDS", 0.2):
            eng.annotate(chess.Board())
        self.assertNotIn("configure", [c[0] for c in calls])

    def test_an_engine_without_the_option(self):
        from knightly.engine.analyse import _clear_hash

        _clear_hash(object())  # nothing to clear: nothing happens


if __name__ == "__main__":
    unittest.main()
