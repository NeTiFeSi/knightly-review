import math
import unittest

import chess
from knightly import nags as n
from knightly.winpct import Eval, K

W, B = chess.WHITE, chess.BLACK


def at(win: float) -> Eval:
    """The evaluation at which White's expected score is `win` (to the centipawn's precision)."""
    return Eval(cp=round(-math.log(100 / win - 1) / K))


def mate(n_: int) -> Eval:
    return Eval(mate=n_, winner=n_ > 0)


class Basic(unittest.TestCase):
    def test_bands(self):
        best = at(70)
        for win, nag in [(66, 0), (64, n.DUBIOUS), (61, n.DUBIOUS), (59, n.MISTAKE), (51, n.MISTAKE), (49, n.BLUNDER)]:
            with self.subTest(win=win):
                self.assertEqual(n.bad(best, at(win), W), nag)

    def test_loss_is_the_movers(self):
        self.assertEqual(n.bad(at(30), at(60), B), n.BLUNDER)
        self.assertEqual(n.bad(at(60), at(30), B), 0)

    def test_longer_mate(self):
        self.assertEqual(n.bad(mate(3), mate(5), W), n.DUBIOUS)
        self.assertEqual(n.bad(mate(3), mate(3), W), 0)
        self.assertEqual(n.bad(mate(-2), mate(-6), B), n.DUBIOUS)

    def test_lost_mate(self):
        self.assertEqual(n.bad(mate(3), Eval(cp=900), W), n.MISTAKE)

    def test_win_rule_beats_the_mate_rule(self):
        self.assertEqual(n.bad(mate(3), Eval(cp=100), W), n.BLUNDER)

    def test_walking_into_a_mate(self):
        self.assertEqual(n.bad(at(50), mate(-4), W), n.BLUNDER)

    def test_being_mated_sooner_is_no_mistake(self):
        self.assertEqual(n.bad(mate(-8), mate(-2), W), 0)

    def test_holds(self):
        self.assertTrue(n.holds(at(70), at(68.2), W))
        self.assertFalse(n.holds(at(70), at(67.5), W))
        self.assertFalse(n.holds(mate(3), mate(5), W))


class Only(unittest.TestCase):
    def test_every_other_move_loses_ten(self):
        self.assertTrue(n.is_only(at(70), [at(59), at(20)], W))
        self.assertFalse(n.is_only(at(70), [at(59), at(63)], W))

    def test_a_single_legal_move_is_not_one(self):
        self.assertFalse(n.is_only(at(70), [], W))


class Refined(unittest.TestCase):
    def nag(self, win=70, good=True, only=False, p=0.5, trap=0.0):
        return n.refined(at(70), at(win), W, good=good, only=only, probability=p, trap=trap)

    def test_good(self):
        self.assertEqual(self.nag(), n.GOOD)

    def test_every_move_holds(self):
        self.assertEqual(self.nag(good=False), 0)

    def test_only(self):
        self.assertEqual(self.nag(only=True), n.ONLY)

    def test_brilliant(self):
        self.assertEqual(self.nag(only=True, p=0.099), n.BRILLIANT)
        self.assertEqual(self.nag(only=True, p=0.10), n.ONLY)
        self.assertEqual(self.nag(p=0.04), n.GOOD)

    def test_rare_but_not_good(self):
        self.assertEqual(self.nag(win=66, good=False, p=0.01), 0)

    def test_interesting(self):
        self.assertEqual(self.nag(win=66, good=False, trap=0.6), n.INTERESTING)
        self.assertEqual(self.nag(win=66, good=False, trap=0.5), 0)
        self.assertEqual(self.nag(trap=0.6), n.INTERESTING)

    def test_priority(self):
        self.assertEqual(self.nag(only=True, trap=0.9), n.ONLY)
        self.assertEqual(self.nag(only=True, p=0.01, trap=0.9), n.BRILLIANT)

    def test_a_bad_move_stays_bad(self):
        self.assertEqual(self.nag(win=55, good=False, p=0.01, trap=0.9), n.MISTAKE)


if __name__ == "__main__":
    unittest.main()
