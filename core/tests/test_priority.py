"""Which mistakes come first."""

import unittest

from knightly import comments, nags, pgnfiles, priority
from knightly.priority import LAST, Mistake


def said(expected, found_at=None):
    return comments.of_error(nags.MISTAKE, 1500, 0.4, "e4", 0.2, expected, found_at)


class Expectation(unittest.TestCase):
    def test_what_the_comment_says(self):
        self.assertEqual(comments.expectation("Loses 12%. " + said(False)), (False, 0, None))
        self.assertEqual(comments.expectation(said(True, 1900)), (True, 1500, 1900))
        self.assertEqual(comments.expectation(said(True)), (True, 1500, None))
        self.assertEqual(comments.expectation(said(True, 1900).replace(" is only", "\nis only")), (True, 1500, 1900))
        self.assertIsNone(comments.expectation("My own words"))


class OfGame(unittest.TestCase):
    def worth(self, comment="", loss=20, date="2026.12.01"):
        pgn = f'[Date "{date}"]\n\n1. e4 e5 2. Ke2 $4 {{ {comment} [%kr loss={loss}] }} (2. Nf3 {{ no }}) Nc6 *'
        (one,) = priority.of_game(pgnfiles.read_mainline(pgn), [3])
        self.assertEqual(one.ply, 3)
        self.assertTrue(one.what.endswith(" e1e2"))
        return one.worth

    def test_a_bigger_loss_is_worth_more_up_to_a_point(self):
        self.assertGreater(self.worth(loss=20), self.worth(loss=10))
        self.assertEqual(self.worth(loss=40), self.worth(loss=90))
        self.assertEqual(self.worth(loss=0), self.worth(loss=1))  # a longer mate loses nothing

    def test_what_is_within_reach_is_worth_more(self):
        order = [self.worth(said(*x)) for x in ((False,), (True, 1800), (True, 2300), (True, None))]
        self.assertEqual(order, sorted(order, reverse=True))
        self.assertEqual(len(set(order)), 4)

    def test_a_recent_game_is_worth_more(self):
        half = self.worth(loss=20, date="2026.10.02") - self.worth(loss=10, date="2026.12.01")
        self.assertAlmostEqual(half, 0)  # 60 days are worth twice the loss
        self.assertLess(self.worth(date="????.??.??"), self.worth(date="2011.01.01"))
        self.assertEqual(self.worth(date="2026.13.40"), self.worth(date="????.??.??"))


class Positions(unittest.TestCase):
    def test_the_most_worth_first(self):
        found = priority.positions([(1, Mistake(1, "a", 65.0), True), (2, Mistake(1, "b", 66.0), True)])
        self.assertLess(found[2], found[1])

    def test_of_the_same_mistake_the_most_recent_comes_early_and_the_others_last(self):
        found = priority.positions([(i, Mistake(1, "a", 60.0 + i), True) for i in (1, 2, 3)])
        self.assertEqual((found[1], found[2]), (LAST, LAST))
        alone = priority.positions([(3, Mistake(1, "a", 63.0), True)])
        self.assertLess(found[3], alone[3])  # made three times

    def test_what_is_being_learned_comes_last(self):
        cards = [(1, Mistake(1, "a", 60.0), False), (2, Mistake(1, "a", 65.0), True)]
        self.assertEqual(priority.positions(cards), {2: LAST})

    def test_positions_stay_in_what_anki_takes(self):
        for worth in (0.0, 500.0):
            (at,) = priority.positions([(1, Mistake(1, "a", worth), True)]).values()
            self.assertTrue(1 <= at < LAST)


if __name__ == "__main__":
    unittest.main()
