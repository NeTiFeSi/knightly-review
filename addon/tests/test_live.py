"""The searches behind the back of a card, with stand-ins for the engines."""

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
class LiveTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import engine, live
        from knightly_review.vendor.knightly.options import Options

        self.module = live
        folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.opts = Options(stockfish_path="sf")
        self.shared = engine.SharedEngine()
        self.open_engine = mock.Mock()
        for target, name, new in (
            (live, "shared", self.shared),
            (live.walk, "open_maia", lambda _: mock.Mock()),
            (live.walk, "open_engine", self.open_engine),
            (live.settings, "USER_FILES", folder),
            (live.settings, "CACHE_PATH", folder / "cache.sqlite"),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def live(self, analyse):
        with mock.patch.object(self.module.Live, "_analyse", analyse):
            live = self.module.Live(self.opts, {}, True, mock.Mock())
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

    def test_the_live_analysis_starts_again_after_a_failure_when_asked(self):
        tried = threading.Semaphore(0)
        fails = [True, True, False]

        def analyse(*_):
            tried.release()
            if fails.pop(0):
                raise RuntimeError("engine process died")

        with self.assertLogs(self.module.log, "ERROR"):
            live = self.live(analyse)
            for errors in (1, 2, 2):
                live.look("board", [])
                self.assertTrue(tried.acquire(timeout=5))
                self.assertFalse(tried.acquire(timeout=0.1))  # not by itself
                self.assertEqual(live.listener.failed.call_count, errors)
        generation, message = live.listener.failed.call_args_list[0].args
        self.assertEqual(generation, 1)
        self.assertIn("engine process died", message)

    def test_maias_moves_are_judged_among_themselves_on_the_players_turn(self):
        from knightly_review.vendor import chess

        uci = chess.Move.from_uci
        scores = {uci("e2e4"): 30, uci("d2d4"): 25, uci("f2f3"): -300}
        asked = []

        def analysis(board, _limit, multipv, root_moves):
            asked.append(root_moves and [m.uci() for m in root_moves])
            moves = [m for m in scores if m in (root_moves or board.legal_moves)][:multipv]
            infos = [{"pv": [m], "score": chess.engine.PovScore(chess.engine.Cp(scores[m]), True)} for m in moves]
            running = mock.MagicMock(multipv=infos)
            running.__enter__.return_value = running
            return running

        policy = [(uci("f2f3"), 0.6), (uci("d2d4"), 0.3), (uci("e2e4"), 0.1)]
        for mine, searched in ((True, [None, ["f2f3", "d2d4", "e2e4"]]), (False, [None])):
            live = self.live(lambda *_: None)
            live.mine, live._generation = mine, 1
            asked.clear()
            for _ in range(2):  # the second time it is known
                live._judge_replies(mock.Mock(analysis=analysis), 1, chess.Board(), policy)
            self.assertEqual(asked, searched)
            self.assertEqual(live.listener.replied.call_count, 2)
            found = {m["uci"]: m["nag"] for m in live.listener.replied.call_args.args[1]}
            self.assertEqual(found, {"d2d4": 1, "f2f3": 4})
        live = self.live(lambda *_: None)
        live.mine, live._generation = True, 1
        live._judge_replies(mock.Mock(analysis=analysis), 1, chess.Board(), [(uci("e2e4"), 0.99)])
        self.assertEqual(
            [m["nag"] for m in live.listener.replied.call_args.args[1]], [1]
        )  # marked, though it is the only one

    def test_threats_are_found_for_the_side_that_is_not_to_move(self):
        from knightly_review.vendor import chess

        board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2")  # Nxe5 is threatened
        scores = {"f3e5": 200, "d2d4": 90, "a2a3": 40}
        asked = []

        def analysis(at, _limit, multipv, root_moves):
            asked.append((at.turn, multipv, root_moves and [m.uci() for m in root_moves]))
            moves = [m.uci() for m in root_moves] if root_moves else list(scores)[:2] if at.turn else ["b8c6"]
            infos = [
                {
                    "pv": [chess.Move.from_uci(m)],
                    "score": chess.engine.PovScore(chess.engine.Cp(scores.get(m, 40)), True),
                }
                for m in moves
            ]
            running = mock.MagicMock(multipv=infos)
            running.__enter__.return_value = running
            return running

        live = self.live(lambda *_: None)
        live._generation = 1
        live.ratings = {chess.WHITE: 1500, chess.BLACK: 1500}
        maia = mock.Mock(policy=lambda *_: [(chess.Move.from_uci("a2a3"), 0.7), (chess.Move.from_uci("f3e5"), 0.2)])
        for _ in range(2):  # the second time they are known
            live._find_threats(mock.Mock(analysis=analysis), maia, 1, board)
        self.assertEqual(asked, [(False, 1, None), (True, 5, None), (True, 1, ["a2a3"])])
        (threat,) = live.listener.threatened.call_args.args[1]
        self.assertEqual((threat["uci"], threat["expected"]), ("f3e5", True))
        self.assertEqual(live.listener.threatened.call_count, 2)

    def test_maia_is_opened_again_after_a_failure_or_with_another_model(self):
        self.opts.maia_model = "a"
        with mock.patch.object(self.module.walk, "open_maia", side_effect=lambda _: object()):
            maia = self.module.Maia(self.opts)
            first = maia.get()
            self.assertIs(maia.get(), first)
            self.opts.maia_model = "b"
            second = maia.get()
            self.assertIsNot(second, first)
            maia.drop()
            self.assertIsNot(maia.get(), second)

    def test_a_dead_engine_does_not_stop_who_asks_for_the_next(self):
        live = self.live(lambda *_: None)
        live._search = mock.Mock()
        live._search.stop.side_effect = RuntimeError("engine event loop dead")
        for ask in (live._interrupt, live.pause, lambda: live.look("board", []), live.close):
            ask()
        self.assertEqual(live._search.stop.call_count, 4)


if __name__ == "__main__":
    unittest.main()
