"""A missed mate in N or fewer (select.missed_mate_moves) is always a candidate and a puzzle, however little win
rate the slower win lost."""

from __future__ import annotations

import unittest

import chess
from helpers import FakeAnalyser, S
from knightly import stats
from knightly.cache import fen_key
from knightly.config import Config
from knightly.model import Eval, Line, Score
from knightly.select import build_card
from knightly.stages.annotate import Unit
from knightly.stages.candidates import Ledger, Selector
from test_core import CFG

FEN = "7k/6pp/8/8/8/8/5PPP/3R2K1 w - - 0 1"  # Rd8# — Rd7 wins too, without a mate
MATE = Line(Score(mate=1, wdl=(1000, 0, 0)), ["d1d8"])
SLOWER = Line(S(900, 990, 10, 0), ["d1d7", "h7h6"])  # half a point below: no mistake by the loss
QUIET = Line(S(800, 985, 15, 0), ["h2h3", "h7h6"])
TABLE = {fen_key(FEN): Eval(20, [MATE, SLOWER, QUIET])}


def cfg(**over) -> Config:
    return Config.from_dict({**CFG, **over})


class MissedMateTest(unittest.TestCase):
    def test_a_puzzle_however_little_it_lost(self):
        card = build_card(chess.Board(FEN), 40, "d1d7", FakeAnalyser(table=TABLE), cfg())
        self.assertIsNotNone(card)
        self.assertLess(card.loss, 1.0)
        self.assertIn("misses a mate in 1", card.comment)
        self.assertEqual(card.alternatives[0].move, "d1d8")

    def test_off_or_longer_than_asked(self):
        self.assertIsNone(build_card(chess.Board(FEN), 40, "d1d7", FakeAnalyser(table=TABLE), cfg(missed_mate_moves=0)))
        slow = {fen_key(FEN): Eval(20, [Line(Score(mate=4, wdl=(1000, 0, 0)), ["d1d8"]), SLOWER, QUIET])}
        self.assertIsNone(build_card(chess.Board(FEN), 40, "d1d7", FakeAnalyser(table=slow), cfg()))

    def test_a_slower_mate_is_no_miss(self):
        slower_mate = Line(Score(mate=3, wdl=(1000, 0, 0)), ["d1d7", "h7h6"])
        table = {fen_key(FEN): Eval(20, [MATE, slower_mate, QUIET])}
        self.assertIsNone(build_card(chess.Board(FEN), 40, "d1d7", FakeAnalyser(table=table), cfg()))

    def test_a_candidate_first_in_its_ply(self):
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
        sel = Selector(cfg(), Ledger())
        self.assertEqual(sel.rank([lossy, miss], 40), [miss, lossy])
        self.assertEqual(sel.tries(miss, 40), [("d1d7", miss.losses()["d1d7"])])
        self.assertEqual(Selector(cfg(missed_mate_moves=0), Ledger()).rank([lossy, miss], 40), [lossy])


if __name__ == "__main__":
    unittest.main()
