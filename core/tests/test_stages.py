"""The stages that make puzzles, one at a time: annotate (losses), select (candidates), the budget and messages."""

from __future__ import annotations

import unittest

import chess
from helpers import SICILIAN, game_from, score_for
from knightly import stats
from knightly.config import Config
from knightly.model import Line
from knightly.progress import Tracker
from knightly.puzzles import Puzzle, puzzle_id
from knightly.stages.annotate import positions
from knightly.stages.budget import UNBOUNDED, Budget, Stop
from knightly.stages.candidates import Ledger, Quota, Selector
from knightly.stages.report import Reporter


def scanned(unit, best_pct: float, played: dict[str, float]):
    """Give `unit` a scan: the best line at `best_pct` and each played move at its win rate (side to move)."""
    white = unit.board.turn == chess.WHITE
    pct = lambda p: score_for(p if white else 100 - p)
    unit.scan = (Line(pct(best_pct), ["best"]), {m: Line(pct(p), [m]) for m, p in played.items()})
    return unit


class AnnotateTest(unittest.TestCase):
    def test_positions_of_one_side(self):
        g = game_from(SICILIAN, white=False, id="g1")
        by_ply = stats.collect([g])
        mine = positions(by_ply, 1, True)
        self.assertEqual([list(u.played) for u in mine], [["c7c5"]])
        self.assertEqual(positions(by_ply, 1, False), [])  # your opponent didn't move at ply 1
        self.assertEqual([list(u.played) for u in positions(by_ply, 0, False)], [["e2e4"]])

    def test_losses_from_the_scan(self):
        u = positions(stats.collect([game_from(SICILIAN, white=False, id="g1")]), 1, True)[0]
        self.assertEqual((u.losses(), u.loss()), ({}, 0.0))  # not scanned yet
        scanned(u, 60, {"c7c5": 45})
        self.assertAlmostEqual(u.loss(), 15, places=0)


class SelectTest(unittest.TestCase):
    def setUp(self):
        self.g = game_from(SICILIAN, white=False, id="g1")
        self.by_ply = stats.collect([self.g])
        self.cfg = Config.from_dict({"min_loss": 4})

    def unit(self, ply=1):
        return positions(self.by_ply, ply, ply % 2 == 1)[0]

    def test_positions_on_cards_or_merged_are_not_offered(self):
        u = self.unit()
        self.assertEqual(Selector(self.cfg, Ledger()).open([u], 1), [u])
        self.assertEqual(Selector(self.cfg, Ledger(claimed={u.pos.key})).open([u], 1), [])
        self.assertEqual(Selector(self.cfg, Ledger(merged={puzzle_id(u.pos.fen, 1)})).open([u], 1), [])
        known = Puzzle(key="k", fen=u.pos.fen, ply=1)
        self.assertEqual(Selector(self.cfg, Ledger.of([known], set())).open([u], 1), [])
        self.assertEqual(Selector(self.cfg, Ledger.of([known], set())).open([u], 3), [u])  # another ply

    def test_a_move_passes_above_half_of_min_loss(self):
        sel = Selector(self.cfg, Ledger())
        u = self.unit()
        self.assertTrue(sel.passes(u, 1, 3))
        self.assertFalse(sel.passes(u, 1, 2))  # half of min_loss (4): not above it


class QuotaTest(unittest.TestCase):
    # A game's mistakes (phase, loss): the opening's 20 % is the biggest.
    MISTAKES = (
        ("opening", 20),
        *(("middlegame", 9), ("middlegame", 7), ("middlegame", 15)),
        *(("endgame", 3), ("endgame", 10), ("endgame", 17)),
    )

    def taken(self, **limits) -> list[tuple[str, float]]:
        """The mistakes a game's quota takes, biggest first, each made into a puzzle."""
        quota = Quota(Config.from_dict(limits).select)
        out = []
        for phase, loss in sorted(self.MISTAKES, key=lambda m: -m[1]):
            if quota.allows(phase):
                out.append((phase, loss))
                quota.made[phase] += 1
        return out

    def test_no_openings_and_four_in_all(self):
        got = self.taken(max_puzzles_per_game=4, max_opening_puzzles=0, max_middlegame_puzzles=4, max_endgame_puzzles=4)
        self.assertEqual(got, [("endgame", 17), ("middlegame", 15), ("endgame", 10), ("middlegame", 9)])

    def test_a_full_phase_lets_a_smaller_mistake_of_another_in(self):
        got = self.taken(max_puzzles_per_game=4, max_opening_puzzles=0, max_middlegame_puzzles=1, max_endgame_puzzles=4)
        self.assertEqual(got, [("endgame", 17), ("middlegame", 15), ("endgame", 10), ("endgame", 3)])

    def test_the_defaults_one_per_phase(self):
        self.assertEqual(self.taken(), [("opening", 20), ("endgame", 17), ("middlegame", 15)])

    def test_no_limits(self):
        got = self.taken(
            max_puzzles_per_game=-1, max_opening_puzzles=-1, max_middlegame_puzzles=-1, max_endgame_puzzles=-1
        )
        self.assertEqual(len(got), len(self.MISTAKES))


class BudgetTest(unittest.TestCase):
    def test_time_and_cards(self):
        t = [0.0]
        b = Budget(1, 5, clock=lambda: t[0])
        b.tick()
        self.assertEqual((b.minutes_left(), b.capped), (1.0, True))
        t[0] = 60
        with self.assertRaises(Stop):
            b.tick()
        free = Budget(0, UNBOUNDED)
        free.tick()
        self.assertEqual((free.minutes_left(), free.capped), (None, False))

    def test_messages(self):
        t = [0.0]
        cards = [2]
        r = Reporter(Tracker(), Budget(3, 10, clock=lambda: t[0]), True, lambda: cards[0])
        self.assertEqual(r.msg("Ply 4"), "Ply 4 (2 of 10 cards made · 3 min left)")
        pre = Reporter(Tracker(), Budget(0, UNBOUNDED), False, lambda: 7)
        self.assertEqual(pre.msg("Ply 4"), "Ply 4 (7 puzzles found)")


if __name__ == "__main__":
    unittest.main()
