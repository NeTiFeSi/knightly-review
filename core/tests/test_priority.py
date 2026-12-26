"""Which mistakes come first."""

import unittest

from knightly import comments, nags, pgnfiles, priority
from knightly.priority import LAST, Card, Mistake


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

    def test_older_files_without_the_number(self):
        def worth(comment, mark):
            pgn = f"1. f3 {mark} {{ {comment} }} *"
            return priority.of_game(pgnfiles.read_mainline(pgn), [1])[0].worth

        self.assertEqual(worth("Loses 12% (54% → 42%).", "$2"), worth("[%kr loss=12]", "$2"))
        marks = [worth("", mark) for mark in ("$6", "$2", "$4")]
        self.assertEqual(marks, sorted(marks))
        self.assertGreater(marks[0], worth("[%kr loss=1]", "$6"))

    def test_what_is_within_reach_is_worth_more(self):
        order = [self.worth(said(*x)) for x in ((False,), (True, 1800), (True, 2300), (True, None))]
        self.assertEqual(order, sorted(order, reverse=True))
        self.assertEqual(len(set(order)), 4)

    def test_the_reach_is_measured_on_lichess(self):
        # 600 points on the game's scale can be 375 on Lichess's.
        near, far = self.worth(said(True, 1800)), self.worth(said(True, 2300))
        self.assertEqual(self.worth(said(True, 2100) + " [%kr gap=375 loss=20]"), near)
        self.assertEqual(self.worth(said(True, 1800) + " [%kr gap=500 loss=20]"), far)

    def test_a_recent_game_is_worth_more(self):
        half = self.worth(loss=20, date="2026.10.02") - self.worth(loss=10, date="2026.12.01")
        self.assertAlmostEqual(half, 0)  # 60 days are worth twice the loss
        self.assertLess(self.worth(date="????.??.??"), self.worth(date="2011.01.01"))
        self.assertEqual(self.worth(date="2026.13.40"), self.worth(date="????.??.??"))


class Positions(unittest.TestCase):
    def at(self, *cards):
        """`cards`: what it is, its worth, and maybe `learned`, `suspended` or `lost` (not in the game any more)."""
        return priority.positions(
            Card(
                i,
                None if "lost" in state else Mistake(1, what, worth),
                new="learned" not in state,
                suspended="suspended" in state,
            )
            for i, (what, worth, *state) in enumerate(cards)
        )

    def test_the_most_worth_first(self):
        found = self.at(("a", 65.0), ("b", 66.0))
        self.assertLess(found[1], found[0])

    def test_of_the_same_mistake_the_most_recent_comes_early_and_the_others_last(self):
        found = self.at(("a", 61.0), ("a", 63.0), ("a", 62.0))
        self.assertEqual((found[0], found[2]), (LAST, LAST))
        self.assertLess(found[1], self.at(("a", 63.0))[0])  # made three times

    def test_what_is_being_learned_comes_last(self):
        self.assertEqual(self.at(("a", 60.0, "learned"), ("a", 65.0)), {1: LAST})

    def test_a_suspended_card_leaves_its_place_to_the_next(self):
        found = self.at(("a", 61.0), ("a", 63.0, "suspended"))
        self.assertEqual(found[1], LAST)
        self.assertLess(found[0], LAST)
        self.assertEqual(self.at(("a", 63.0, "suspended")), {0: LAST})

    def test_a_card_whose_mistake_is_gone_comes_last(self):
        self.assertEqual(self.at(("a", 61.0, "lost")), {0: LAST})

    def test_positions_stay_in_what_anki_takes(self):
        for worth in (0.0, 500.0):
            self.assertTrue(1 <= self.at(("a", worth))[0] < LAST)


if __name__ == "__main__":
    unittest.main()
