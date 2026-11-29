"""A solution tree's probe (`Engine.probe`, `stopping.TreeStopper`): the good moves and the first other one."""

import tempfile
import unittest
from pathlib import Path

import chess
import chess.engine
from helpers import FakeAnalysis
from knightly.cache import SqliteCache, fen_key
from knightly.config import Config
from knightly.engine import stopping
from knightly.engine.analyse import PROBE_LINES, Engine
from knightly.model import Eval, Line, Score


def info(depth: int, k: int, move: str, wdl: tuple[int, int, int], mate: int | None = None) -> dict:
    return {
        "depth": depth,
        "multipv": k,
        "nodes": 1000 * depth,
        "nps": 500000,
        "time": 0.01 * depth,
        "pv": [chess.Move.from_uci(move)],
        "score": chess.engine.PovScore(chess.engine.Mate(mate) if mate else chess.engine.Cp(0), chess.WHITE),
        "wdl": chess.engine.PovWdl(chess.engine.Wdl(*wdl), chess.WHITE),
    }


class Proc:
    """A Stockfish process with a fixed value per move (WDL from White's side), the same at every depth. Each search
    reports its `multipv` best moves among the root moves, depth by depth up to the limit's depth."""

    def __init__(self, values: dict[str, tuple[int, int, int]], mate: dict[str, int] | None = None):
        self.values, self.mate = values, mate or {}
        self.calls: list[tuple] = []
        self.streams: list[FakeAnalysis] = []

    def analysis(self, board, limit, multipv, root_moves=None):
        self.calls.append((limit, multipv, [m.uci() for m in root_moves] if root_moves else None))
        moves = [m.uci() for m in (root_moves or board.legal_moves)]
        ranked = sorted(moves, key=lambda m: -(self.values[m][0] + self.values[m][1] / 2))[:multipv]
        infos = [
            info(d, k, m, self.values[m], self.mate.get(m))
            for d in range(1, limit.depth + 1)
            for k, m in enumerate(ranked, start=1)
        ]
        a = FakeAnalysis(infos)
        self.streams.append(a)
        return a


def even(board: chess.Board, **special) -> dict[str, tuple[int, int, int]]:
    """Every legal move a dead draw, except the ones given."""
    return {m.uci(): special.get(m.uci(), (0, 1000, 0)) for m in board.legal_moves}


class ProbeTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.cache = SqliteCache(Path(d.name) / "c.sqlite")
        self.addCleanup(self.cache.close)
        self.board = chess.Board()

    def engine(self, proc) -> Engine:
        eng = Engine(Config.from_dict({"sf_depth": 13}), self.cache)
        eng.pool.inject(proc)
        return eng

    def test_one_search_when_a_move_that_is_not_good_is_among_the_first_lines(self):
        values = even(self.board, e2e4=(100, 900, 0), d2d4=(90, 910, 0))  # 55, 54.5, then 50 for the rest
        proc = Proc(values)
        ev = self.engine(proc).probe(self.board, 1.0, 5.0)
        self.assertEqual(len(proc.calls), 1)
        self.assertEqual(proc.calls[0][1], PROBE_LINES)
        self.assertEqual([l.moves[0] for l in ev.lines[:2]], ["e2e4", "d2d4"])
        self.assertEqual(len(ev.lines), PROBE_LINES)  # the batch: two good moves, then the first other one
        self.assertEqual(ev.source, "probe")

    def test_more_lines_from_the_moves_not_seen_while_every_line_is_good(self):
        good = ("e2e4", "d2d4", "g1f3", "c2c4", "b1c3", "e2e3")
        values = {m.uci(): (0, 900, 100) for m in self.board.legal_moves}  # 45: 5 below the good ones
        values.update({m: (0, 1000, 0) for m in good})
        proc = Proc(values)
        ev = self.engine(proc).probe(self.board, 1.0, None)
        self.assertEqual(len(proc.calls), 2)
        first = {l.moves[0] for l in ev.lines[:PROBE_LINES]}
        self.assertTrue(first <= set(good))
        self.assertEqual(set(proc.calls[1][2]), {m.uci() for m in self.board.legal_moves} - first)
        self.assertTrue(set(good) <= {l.moves[0] for l in ev.lines})

    def test_the_search_stops_when_its_answers_hold_and_never_goes_past_the_full_depth(self):
        proc = Proc(even(self.board, e2e4=(100, 900, 0)))
        ev = self.engine(proc).probe(self.board, 1.0, 5.0)
        self.assertEqual(proc.calls[0][0].depth, 13)
        self.assertTrue(proc.streams[0].stopped)
        self.assertEqual(ev.depth, stopping.TREE_D_MIN)  # the same answers at every depth: stable at TREE_D_MIN

    def test_a_mate_in_the_best_line_stops_at_once(self):
        proc = Proc(even(self.board, e2e4=(1000, 0, 0)), mate={"e2e4": 3})
        ev = self.engine(proc).probe(self.board, 1.0, 5.0)
        self.assertEqual(ev.lines[0].score.mate, 3)
        self.assertEqual(ev.depth, 1)

    def test_cached_by_position_and_question(self):
        proc = Proc(even(self.board, e2e4=(100, 900, 0)))
        eng = self.engine(proc)
        eng.probe(self.board, 1.0, 5.0)
        eng.probe(self.board, 1.0, 5.0)
        self.assertEqual(len(proc.calls), 1)
        eng.probe(self.board, 1.0, None)  # another question: searched again
        self.assertEqual(len(proc.calls), 2)
        self.assertIsNotNone(self.cache.get_tree_eval(fen_key(self.board.fen()), stopping.TREE_VERSION))

    def test_a_cached_full_search_answers_without_a_search(self):
        full = Eval(
            13, [Line(Score(cp=10, wdl=(100, 900, 0)), ["e2e4"]), Line(Score(cp=0, wdl=(0, 1000, 0)), ["d2d4"])]
        )
        self.cache.put_eval(fen_key(self.board.fen()), full)
        proc = Proc(even(self.board))
        ev = self.engine(proc).probe(self.board, 1.0, 5.0)
        self.assertEqual(proc.calls, [])
        self.assertEqual(ev, full)


class TreeStopperTest(unittest.TestCase):
    def cp(self, depth, *lines):
        return stopping.Checkpoint(depth, 1000, [Line(Score(cp=0, wdl=w), [m]) for m, w in lines])

    def test_a_close_move_and_a_far_one_are_different_answers_for_the_solver(self):
        s = stopping.TreeStopper(True, 1.0, 5.0)
        close = s.decision(self.cp(8, ("e2e4", (100, 900, 0)), ("d2d4", (70, 930, 0))))  # 55 vs 53.5: close
        far = s.decision(self.cp(8, ("e2e4", (100, 900, 0)), ("d2d4", (0, 1000, 0))))  # 55 vs 50: past GAP
        self.assertNotEqual(close, far)
        opp = stopping.TreeStopper(True, 1.0, None)  # the defender: no GAP, both are just not good
        self.assertEqual(
            opp.decision(self.cp(8, ("e2e4", (100, 900, 0)), ("d2d4", (70, 930, 0)))),
            opp.decision(self.cp(8, ("e2e4", (100, 900, 0)), ("d2d4", (0, 1000, 0)))),
        )

    def test_stable_only_from_d_min(self):
        s = stopping.TreeStopper(True, 1.0, 5.0)
        lines = (("e2e4", (100, 900, 0)), ("d2d4", (0, 1000, 0)))
        done = [s.done(self.cp(d, *lines)) for d in range(1, 14)]
        self.assertEqual(done.index(True) + 1, stopping.TREE_D_MIN)


if __name__ == "__main__":
    unittest.main()
