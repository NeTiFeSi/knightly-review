"""The one Stockfish the add-on's parts take turns on, with a stand-in engine."""

from __future__ import annotations

import pathlib
import sys
import threading
import unittest
from unittest import mock

ADDON = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON))
HAVE_BUILD = (ADDON / "knightly_review" / "vendor" / "knightly").is_dir()


class Options:
    stockfish_path, hash_mb = "stockfish", 16

    def engine_threads(self):
        return 1


@unittest.skipUnless(HAVE_BUILD, "needs build.py --dev")
class SharedEngineTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import engine

        self.opened = []
        patch = mock.patch.object(engine.walk, "open_engine", side_effect=self.open)
        patch.start()
        self.addCleanup(patch.stop)
        self.shared = engine.SharedEngine()

    def open(self, _opts):
        self.opened.append(mock.Mock())
        return self.opened[-1]

    def test_one_process_for_every_use(self):
        with self.shared.use(Options()) as first:
            pass
        self.shared.per_search(Options()).analyse("board")
        self.assertEqual(len(self.opened), 1)
        first.analyse.assert_called_once_with("board")

    def test_a_long_use_gives_way_to_a_short_one(self):
        inside, stop, order = threading.Event(), threading.Event(), []

        def long():
            with self.shared.use(Options(), stop.set):
                inside.set()
                stop.wait(5)
                order.append("long left")

        thread = threading.Thread(target=long)
        thread.start()
        inside.wait(5)
        with self.shared.use(Options()):
            order.append("short")
        thread.join(5)
        self.assertEqual(order, ["long left", "short"])

    def test_new_settings_or_a_failure_replace_the_process(self):
        with self.shared.use(Options()):
            pass
        opts = Options()
        opts.hash_mb = 32
        with self.assertRaises(RuntimeError), self.shared.use(opts):
            raise RuntimeError("died")
        with self.shared.use(opts):
            pass
        self.assertEqual(len(self.opened), 3)
        self.assertEqual([e.close.call_count for e in self.opened], [1, 1, 0])


if __name__ == "__main__":
    unittest.main()
