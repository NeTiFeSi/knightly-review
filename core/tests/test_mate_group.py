"""A mate position (the best line is a forced mate, for either side) is judged against the other mate positions,
not against its ply: its own group's threshold decides, and a slower win that loses little is no puzzle unless
that group says so."""

from __future__ import annotations

import unittest

import chess
from helpers import FakeAnalyser, S
from knightly import stats
from knightly import thresholds as th
from knightly.cache import fen_key
from knightly.config import Config
from knightly.model import Eval, Line, Score
from knightly.select import build_card
from knightly.stages.annotate import Unit
from knightly.stages.candidates import Ledger, Selector
from knightly.thresholds import MIN_SAMPLES, compute
from test_core import CFG

FEN = "7k/6pp/8/8/8/8/5PPP/3R2K1 w - - 0 1"  # Rd8# — Rd7 wins too, without a mate
MATE = Line(Score(mate=1, wdl=(1000, 0, 0)), ["d1d8"])
SLOWER = Line(S(900, 990, 10, 0), ["d1d7", "h7h6"])  # 0.5 points below the mate
QUIET = Line(S(800, 985, 15, 0), ["h2h3", "h7h6"])
TABLE = {fen_key(FEN): Eval(20, [MATE, SLOWER, QUIET])}


def cfg(**over) -> Config:
    return Config.from_dict({**CFG, **over})


def mate_group(loss: float, floor: float = 0.1):
    """Thresholds whose mate group has enough samples, all at `loss`: its threshold is `loss` (MAD 0)."""
    return compute([(th.MATE, loss)] * MIN_SAMPLES, k=1.0, floor=floor)


class MateGroupTest(unittest.TestCase):
    def test_no_thresholds_means_the_floor(self):
        # the floor (select.min_loss, 1 point) is above the 0.5 the slower win lost: no puzzle
        self.assertIsNone(build_card(chess.Board(FEN), 40, "d1d7", FakeAnalyser(table=TABLE), cfg()))

    def test_the_mate_group_threshold_decides(self):
        # the mate group's threshold is 0.2, under the 0.5 the slower win lost: a puzzle
        card = build_card(chess.Board(FEN), 40, "d1d7", FakeAnalyser(table=TABLE), cfg(), thresholds=mate_group(0.2))
        self.assertIsNotNone(card)
        self.assertLess(card.loss, 1.0)
        self.assertEqual(card.alternatives[0].move, "d1d8")

    def test_a_high_mate_group_threshold_keeps_the_slower_win_out(self):
        # the mate group says 2.0: the 0.5 loss is no puzzle, though the non-mate group would pass it
        card = build_card(chess.Board(FEN), 40, "d1d7", FakeAnalyser(table=TABLE), cfg(), thresholds=mate_group(2.0))
        self.assertIsNone(card)

    def test_a_mate_position_takes_the_mate_group_in_the_selector(self):
        board = chess.Board(FEN)
        miss = Unit(stats.Pos(FEN, 40), True, board, {"d1d7": stats.MoveStat(mine=1)}, scan=(MATE, {"d1d7": SLOWER}))
        other_fen = "7k/6pp/8/8/8/8/5PPP/3R2K1 b - - 0 1"
        lossy = Unit(
            stats.Pos(other_fen, 40),
            True,
            chess.Board(other_fen),
            {"h7h6": stats.MoveStat(mine=1)},
            scan=(Line(S(0, 300, 400, 300), ["g7g6"]), {"h7h6": Line(S(-300, 600, 300, 100), ["h7h6"])}),
        )
        self.assertTrue(miss.is_mate())
        self.assertFalse(lossy.is_mate())
        sel = Selector(cfg(), Ledger(), mate_group(2.0))
        # the mate position's group sets 2.0 (1.0 at the scan): its 0.5 loss is not a candidate
        self.assertEqual(sel.rank([miss], 40), [])
        self.assertEqual(sel.rank([lossy], 40), [lossy])  # the non-mate ply group is the floor here
        self.assertEqual(sel.tries(miss, 40), [])


if __name__ == "__main__":
    unittest.main()
