"""The live analysis and the game database behind the back of a card, with stand-ins for the engines and Anki."""

from __future__ import annotations

import pathlib
import sys
import tempfile
import threading
import unittest
from unittest import mock

ADDON = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON))
HAVE_BUILD = (ADDON / "knightly_review" / "vendor" / "knightly").is_dir()
try:
    import aqt  # noqa: F401

    HAVE_AQT = True
except ImportError:
    HAVE_AQT = False


@unittest.skipUnless(HAVE_BUILD and HAVE_AQT, "needs build.py --dev and aqt")
class ExpandTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import engine, expand
        from knightly_review.vendor.knightly.options import Account, Options

        self.expand = expand
        folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.opts = Options(accounts=[Account("lichess", "me")], pgn_dir=str(folder), stockfish_path="sf")
        self.shared = engine.SharedEngine()
        self.open_engine = mock.Mock()
        for target, name, new in (
            (expand, "shared", self.shared),
            (expand, "_index", None),
            (expand.walk, "open_maia", lambda _: mock.Mock()),
            (expand.walk, "open_engine", self.open_engine),
            (expand.settings, "USER_FILES", folder),
            (expand.settings, "CACHE_PATH", folder / "cache.sqlite"),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def live(self, analyse):
        with mock.patch.object(self.expand.Live, "_analyse", analyse):
            live = self.expand.Live(self.opts, {}, True, mock.Mock(), mock.Mock(), mock.Mock())
        live._analyse = analyse.__get__(live)
        self.addCleanup(live.close)
        return live

    def test_held_analysis_leaves_the_engine_and_comes_back(self):
        started = threading.Semaphore(0)

        def analyse(live, _engine, _maia, _cache, generation, *_):
            started.release()
            while live._current(generation):
                threading.Event().wait(0.005)

        live = self.live(analyse)
        live.look("board", [])
        self.assertTrue(started.acquire(timeout=5))
        live.hold(True)
        with self.shared.use(self.opts):
            pass
        self.assertFalse(started.acquire(timeout=0.2))
        live.hold(False)
        self.assertTrue(started.acquire(timeout=5))

    def test_live_analysis_closed_while_it_waits_opens_no_engine(self):
        live = self.live(lambda *_: None)
        with self.shared._turn(None):
            live.look("board", [])
            while live._target is not None:
                threading.Event().wait(0.005)
            live.close()
        with self.shared._turn(lambda: None):
            pass
        for thread in threading.enumerate():
            if thread.name == "knightly-live":
                thread.join(5)
        self.open_engine.assert_not_called()

    def test_a_dead_engine_does_not_stop_who_asks_for_the_next(self):
        live = self.live(lambda *_: None)
        live._search = mock.Mock()
        live._search.stop.side_effect = RuntimeError("engine event loop dead")
        for ask in (live._interrupt, live.pause, lambda: live.look("board", []), live.close):
            ask()
        self.assertEqual(live._search.stop.call_count, 4)

    def test_the_index_is_brought_up_to_date_when_the_day_changes(self):
        for days, updates in ((30, 2), (0, 1)):
            self.opts.history_days = days
            with (
                mock.patch.object(self.expand.database, "update") as update,
                mock.patch.object(self.expand.time, "strftime", side_effect=["2026-12-20", "2026-12-20", "2026-12-21"]),
            ):
                for _ in range(3):
                    self.expand._database(self.opts)
            self.assertEqual(update.call_count, updates)

    def test_other_filters_make_another_index(self):
        first = self.expand._database(self.opts)
        self.assertIs(self.expand._database(self.opts), first)
        self.opts.rated_only = not self.opts.rated_only
        self.assertIsNot(self.expand._database(self.opts), first)


if __name__ == "__main__":
    unittest.main()
