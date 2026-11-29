"""The cache records the depth a search REACHED (the shallowest of its lines), never the depth it asked for.

A search can end short of the depth asked: the full search has a wall-clock cap (analyse.FULL_SEARCH_SECONDS, against
Stockfish's search explosions), a stop or a node cap ends others. If such a search were saved under the depth asked,
it would answer every later request for that depth, shallow forever. These tests fail if any writer saves another
depth, or if the cache API lets one be passed again."""

import inspect
import sqlite3
import tempfile
import unittest
from pathlib import Path

import chess
import chess.engine
from helpers import FakeAnalysis, scholar_game, sf_info
from knightly.cache import Cache, SqliteCache, fen_key
from knightly.config import Config
from knightly.engine import analyse, stopping
from knightly.engine.analyse import Engine
from knightly.model import Eval, Line, Score
from knightly.stages.annotate import annotate_game


def tmpcache(test: unittest.TestCase) -> SqliteCache:
    d = tempfile.TemporaryDirectory()
    test.addCleanup(d.cleanup)
    c = SqliteCache(Path(d.name) / "c.sqlite")
    test.addCleanup(c.close)
    return c


def stored_effort(cache: SqliteCache, table: str, key: str) -> list[int]:
    """The depth column the cache wrote, read straight from the database (not through the API under test)."""
    db = sqlite3.connect(cache.path)
    try:
        return [r[0] for r in db.execute(f"SELECT effort FROM {table} WHERE fen_key=?", (key,))]
    finally:
        db.close()


def line(depth: int, k: int, move: str, cp: int = 20) -> dict:
    """One MultiPV line of a Stockfish report at `depth`."""
    info = sf_info(depth, move=move, cp=cp)
    info["multipv"] = k
    return info


class FullSearch:
    """A Stockfish process whose full search ends with the given depth per line (as if stopped or capped there),
    recording the limit it was given."""

    def __init__(self, final_depths: list[int], moves=("e2e4", "d2d4", "g1f3")):
        self.final_depths, self.moves = final_depths, moves
        self.limits: list[chess.engine.Limit] = []

    def analysis(self, board, limit, multipv, root_moves=None):
        self.limits.append(limit)
        infos = []
        top = max(self.final_depths)
        for d in range(1, top + 1):  # every line reported at each depth it got to, as Stockfish streams them
            for k, (reached, mv) in enumerate(zip(self.final_depths, self.moves), start=1):
                if d <= reached:
                    infos.append(line(d, k, mv, cp=30 - k))
        return FakeAnalysis(infos)


def engine(cache, proc, depth=13) -> Engine:
    eng = Engine(Config.from_dict({"sf_depth": depth}), cache)
    eng.pool.inject(proc)
    return eng


class CacheApiTest(unittest.TestCase):
    """The API itself takes no depth: the only depth it can save is the one inside the result."""

    def test_put_eval_and_put_scan_take_no_depth_argument(self):
        for cls in (SqliteCache, Cache):
            self.assertEqual(list(inspect.signature(cls.put_eval).parameters), ["self", "key", "ev"], cls)
            self.assertEqual(list(inspect.signature(cls.put_scan).parameters), ["self", "key", "found"], cls)

    def test_put_eval_saves_the_depth_inside_the_eval(self):
        c = tmpcache(self)
        c.put_eval("p", Eval(11, [Line(Score(cp=5), ["e2e4"])]))
        self.assertEqual(stored_effort(c, "evals", "p"), [11])
        self.assertIsNotNone(c.get_eval("p", min_effort=11))
        self.assertIsNone(c.get_eval("p", min_effort=12))

    def test_put_scan_saves_each_scans_own_depth(self):
        c = tmpcache(self)
        c.put_scan("p", {"": Eval(9, [Line(Score(cp=5), ["e2e4"])]), "d2d4": Eval(7, [Line(Score(cp=1), ["d2d4"])])})
        db = sqlite3.connect(c.path)
        self.addCleanup(db.close)
        rows = dict(db.execute("SELECT move, effort FROM scans WHERE fen_key='p'"))
        self.assertEqual(rows, {"": 9, "d2d4": 7})


class FullSearchDepthTest(unittest.TestCase):
    """`Engine.evaluate`: the depth saved is the shallowest line's, whatever depth was asked."""

    def check(self, final_depths: list[int], asked: int = 13) -> tuple[Engine, FullSearch, Eval]:
        c = tmpcache(self)
        proc = FullSearch(final_depths)
        eng = engine(c, proc, depth=asked)
        b = chess.Board()
        ev = eng.evaluate(b)
        key = fen_key(b.fen())
        reached = min(final_depths)
        self.assertEqual(ev.depth, reached, "the Eval must carry the depth reached")
        self.assertEqual(stored_effort(c, "evals", key), [reached], "the cache must record the depth reached")
        if reached != asked:
            self.assertNotEqual(stored_effort(c, "evals", key), [asked], "never the depth asked")
        self.cache = c
        return eng, proc, ev

    def test_a_search_that_reaches_the_depth_asked_is_saved_at_it(self):
        self.check([13, 13, 13])

    def test_a_search_cut_short_on_one_line_is_saved_at_that_lines_depth(self):
        self.check([13, 13, 12])  # e.g. the time cap ended the iteration before the last line got to 13

    def test_a_search_cut_short_on_every_line_is_saved_at_the_reached_depth(self):
        self.check([9, 9, 9])

    def test_lines_at_different_depths_save_the_shallowest(self):
        self.check([13, 11, 12])

    def test_a_search_cut_short_is_searched_again_next_time(self):
        eng, proc, _ = self.check([13, 12, 13])
        eng.evaluate(chess.Board())
        self.assertEqual(len(proc.limits), 2, "a shallower result must not stand for the depth asked")

    def test_a_search_that_reached_the_depth_is_not_searched_again(self):
        eng, proc, _ = self.check([13, 13, 13])
        eng.evaluate(chess.Board())
        self.assertEqual(len(proc.limits), 1)

    def test_the_full_search_has_a_time_cap_on_top_of_its_depth(self):
        _, proc, _ = self.check([13, 13, 13])
        self.assertEqual(proc.limits[0].depth, 13)
        self.assertEqual(proc.limits[0].time, analyse.FULL_SEARCH_SECONDS)


class AnnotationDepthTest(unittest.TestCase):
    """The annotation's search (`Engine.annotate`) and the annotation rows (`annotate_game`) save the depth reached."""

    def test_a_streamed_search_that_ends_mid_depth_saves_the_last_complete_depth(self):
        c = tmpcache(self)

        class Proc:
            def analysis(self, board, limit, multipv, root_moves=None):
                # Both lines to depth 4, then only the first line reaches 5 before the stream ends (capped).
                infos = [line(d, k, mv) for d in range(1, 5) for k, mv in ((1, "e2e4"), (2, "d2d4"))]
                return FakeAnalysis([*infos, line(5, 1, "e2e4")])

        eng = engine(c, Proc())
        b = chess.Board()
        ev = eng.annotate(b)
        self.assertEqual(ev["depth"], 4)
        self.assertEqual({l.depth for l in ev["lines"]}, {4})
        saved = c.get_game_eval(fen_key(b.fen()), stopping.VERSION)
        self.assertEqual(saved["depth"], 4)

    def test_annotation_rows_record_the_shallowest_line_of_their_search(self):
        g = scholar_game()
        rows = {}

        class An:
            def annotate(self, board, moves=(), deeper=0):
                played = next(iter(moves)) if moves else next(iter(board.legal_moves)).uci()
                other = next(m.uci() for m in board.legal_moves if m.uci() != played)
                lines = [
                    Line(Score(cp=20, wdl=(300, 650, 50)), [played], 9),
                    Line(Score(cp=10, wdl=(280, 660, 60)), [other], 7),
                ]
                return {"lines": lines, "depth": 7, "why": "stable", "moves": {}}

        def put(key, ply, code, depth, data):
            rows[(key, ply, code)] = depth

        n = annotate_game(An(), Config.from_dict({}), g, (1, 0), {}, put)
        self.assertGreater(n, 0)
        self.assertEqual(set(rows.values()), {7})  # min(9, 7): never a deeper or an asked-for depth


if __name__ == "__main__":
    unittest.main()
