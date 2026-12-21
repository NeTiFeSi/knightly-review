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
        self.opened.append(mock.MagicMock())
        return self.opened[-1]

    def test_one_process_for_every_use(self):
        with self.shared.use(Options()) as first:
            pass
        self.shared.per_search(Options(), threading.Event()).analyse("board", mock.Mock(time=1), multipv=2)
        self.assertEqual(len(self.opened), 1)
        first.analysis.assert_called_once()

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

    def test_a_process_that_died_while_idle_is_replaced(self):
        with self.shared.use(Options()) as first:
            pass
        first.ping.side_effect = RuntimeError("dead")
        with self.shared.use(Options()) as second:
            self.assertIsNot(second, first)
        first.close.assert_called_once()

    def test_nothing_that_waited_starts_it_again_after_close(self):
        from knightly_review.vendor.knightly import http

        cancel, raised = threading.Event(), []

        def late():
            try:
                self.shared.per_search(Options(), cancel).analyse("board", mock.Mock(time=1), multipv=2)
            except http.Cancelled:
                raised.append(True)

        with self.shared.use(Options()) as engine:
            thread = threading.Thread(target=late)
            thread.start()
            cancel.set()
            closed = threading.Event()
            engine.close.side_effect = closed.set
            self.shared.close()
        thread.join(5)
        self.assertTrue(closed.wait(5))
        self.assertEqual((raised, len(self.opened)), ([True], 1))

    def test_stopping_ends_the_search_that_is_running(self):
        from knightly_review.vendor.knightly import http

        running, stopped, raised = threading.Event(), threading.Event(), []
        with self.shared.use(Options()) as engine:
            pass
        search = mock.MagicMock()
        search.wait.side_effect = lambda: (running.set(), stopped.wait(5))
        search.stop.side_effect = stopped.set
        engine.analysis.return_value = search
        grower = self.shared.per_search(Options(), threading.Event())

        def work():
            try:
                grower.analyse("board", mock.Mock(time=1), multipv=2)
            except http.Cancelled:
                raised.append(True)

        thread = threading.Thread(target=work)
        thread.start()
        self.assertTrue(running.wait(5))
        grower.stop()
        thread.join(5)
        self.assertEqual((raised, engine.close.call_count), ([True], 0))

    def test_short_uses_get_their_turn_in_order(self):
        order = []

        def one():
            with self.shared.use(Options()):
                order.append("one")

        thread = threading.Thread(target=one)
        with self.shared.use(Options()):
            thread.start()
            while not self.shared._waiting:
                threading.Event().wait(0.005)
        with self.shared.use(Options()):  # asks again at once, but after the one that waited
            order.append("again")
        thread.join(5)
        self.assertEqual(order, ["one", "again"])

    def test_an_interrupt_that_fails_leaves_nothing_in_the_queue(self):
        inside, leave = threading.Event(), threading.Event()

        def long():
            with self.shared.use(Options(), mock.Mock(side_effect=RuntimeError("dead"))):
                inside.set()
                leave.wait(5)

        thread = threading.Thread(target=long)
        thread.start()
        inside.wait(5)
        with self.assertRaises(RuntimeError), self.shared.use(Options()):
            pass
        self.assertFalse(self.shared._waiting)
        leave.set()
        thread.join(5)


if __name__ == "__main__":
    unittest.main()
