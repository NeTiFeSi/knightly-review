"""The run loop, with the annotation itself stubbed out: order, resuming, failures and whose games count."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from knightly import http, pgnfiles, walk
from knightly.cache import SqliteCache
from knightly.options import Account, Options
from test_pgnfiles import game


class Walk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "out"
        self.cache = SqliteCache(Path(tmp.name) / "cache.sqlite")
        self.addCleanup(self.cache.close)
        self.opts = Options(
            accounts=[Account("lichess", "me")], pgn_dir=str(self.dir), stockfish_path="sf", maia_model="m"
        )
        self.cache.put_games(
            [*(game(id=i, end_ts=t, time_class="blitz") for i, t in [("old", 1000), ("new", 3000), ("mid", 2000)])],
            user="me",
        )
        self.seen: list[str] = []

        def annotate(g, *_):
            if g.id in self.failing:
                raise RuntimeError("boom")
            self.seen.append(g.id)
            return pgnfiles.of_game(g)

        self.failing: set[str] = set()
        for name, new in {
            "fetch": lambda *a: None,
            "open_engine": lambda _: mock.Mock(),
            "open_maia": lambda _: object(),
            "annotate_one": annotate,
        }.items():
            p = mock.patch.object(walk, name, new)
            p.start()
            self.addCleanup(p.stop)

    def test_newest_first(self):
        res = walk.run(self.opts, self.cache)
        self.assertEqual(self.seen, ["new", "mid", "old"])
        self.assertEqual(len(res.written), 3)

    def test_old_comments_are_put_on_the_scale_of_the_site_once(self):
        with mock.patch.object(walk.rescale, "folder", return_value=([Path("a"), Path("b")], True)) as rescaled:
            told = []
            for _ in range(2):
                walk.run(self.opts, self.cache, on_file=told.append)
            self.assertEqual(rescaled.call_count, 1)
            self.assertEqual(told[0], Path("b"))
            self.assertEqual(len(told), 4)
            self.opts.pgn_dir = str(self.dir.parent / "other")
            walk.run(self.opts, self.cache)
            self.assertEqual(rescaled.call_count, 2)

    def test_old_comments_that_could_not_be_changed_are_tried_again(self):
        with mock.patch.object(walk.rescale, "folder", return_value=([], False)) as rescaled:
            for _ in range(2):
                walk.run(self.opts, self.cache)
            self.assertEqual(rescaled.call_count, 2)

    def test_resumes(self):
        walk.run(self.opts, self.cache, limit=1)
        walk.run(self.opts, self.cache)
        self.assertEqual(self.seen, ["new", "mid", "old"])

    def test_a_game_that_fails_does_not_stop_the_run(self):
        self.failing = {"mid"}
        with self.assertLogs("knightly.walk"):
            res = walk.run(self.opts, self.cache)
        self.assertEqual(self.seen, ["new", "old"])
        self.assertEqual(len(res.warnings), 1)

    def test_cancel(self):
        ev = threading.Event()
        with self.assertRaises(http.Cancelled):
            walk.run(self.opts, self.cache, cancel=ev, on_file=lambda _: ev.set())
        self.assertEqual(self.seen, ["new"])

    def test_side(self):
        self.assertTrue(walk.side(game(), self.opts))
        self.assertFalse(walk.side(game(white="x", black="ME"), self.opts))
        self.assertIsNone(walk.side(game(white="x", black="y"), self.opts))

    def test_old_settings_drop_other_players(self):
        o = Options.from_dict(
            {"accounts": [{"source": "lichess", "name": "rival", "role": "other"}, {"source": "lichess", "name": "me"}]}
        )
        self.assertEqual(o.accounts, [Account("lichess", "me")])


class OpenEngine(unittest.TestCase):
    def test_an_engine_that_cannot_be_configured_is_closed(self):
        engine = mock.Mock(options={"Hash": None})
        engine.configure.side_effect = TimeoutError
        with (
            mock.patch.object(walk.chess.engine.SimpleEngine, "popen_uci", return_value=engine),
            self.assertRaises(TimeoutError),
        ):
            walk.open_engine(Options(stockfish_path="sf"))
        engine.close.assert_called_once()


class EndNote(unittest.TestCase):
    def test_a_new_file_says_where_the_game_ended(self):
        with (
            mock.patch.object(walk, "Annotator"),
            mock.patch.object(walk.summary, "add", side_effect=ValueError),
            self.assertLogs("knightly.walk", "ERROR"),
        ):
            pg = walk.annotate_one(game(), Options(), None, None, threading.Event())
        self.assertEqual(["[%end]" in n.comment for n in pg.mainline()], [False, True])


if __name__ == "__main__":
    unittest.main()
