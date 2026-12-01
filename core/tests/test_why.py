"""The explanation of an alternative (why.py): the measured effects and the fixed text, on synthetic profiles."""

import unittest

import chess
from knightly.pillars import CRITERIA
from knightly.why import chooser_profile, measure, move_text, tactic_text


def P(**kw: float | None) -> dict:
    """A profile with every criterion set (0 unless given)."""
    return {c: kw.get(c, 0.0) for c in CRITERIA}


class MeasureTest(unittest.TestCase):
    def test_the_criterion_that_separates_the_groups_has_the_largest_effect(self):
        accepted = [P(activity=1.0 + i * 0.1, space=0.0 + i * 0.1) for i in range(4)]
        rejected = [P(activity=-1.0 + i * 0.1, space=0.0 + i * 0.1) for i in range(4)]
        m = measure(accepted, rejected)
        self.assertGreater(m.effect["activity"], 0)
        self.assertEqual(m.effect["space"], 0)  # no difference between the groups on space

    def test_a_group_with_one_position_gives_no_effect(self):
        m = measure([P(activity=1.0)], [P(activity=0.0), P(activity=0.5)])
        self.assertIsNone(m.effect["activity"])

    def test_missing_values_are_left_out_of_the_means(self):
        accepted = [P(king_safety=None), P(king_safety=2.0), P(king_safety=2.0)]
        rejected = [P(king_safety=0.0), P(king_safety=0.0), P(king_safety=0.0)]
        m = measure(accepted, rejected)
        self.assertEqual(m.accepted["king_safety"], 2.0)
        self.assertEqual(m.rejected["king_safety"], 0.0)


class MoveTextTest(unittest.TestCase):
    def setUp(self):
        accepted = [
            P(activity=1.0, king_safety=0.0),
            P(activity=1.2, king_safety=0.1),
            P(activity=0.8, king_safety=-0.1),
        ]
        rejected = [
            P(activity=-1.0, king_safety=0.0),
            P(activity=-1.1, king_safety=0.1),
            P(activity=-0.9, king_safety=-0.1),
        ]
        self.m = measure(accepted, rejected)

    def test_a_move_on_the_rejected_side_says_what_it_loses(self):
        text = move_text(P(activity=-1.0), self.m)
        self.assertEqual(
            text, "The position turns on activity. This move loses activity, which the accepted moves keep."
        )

    def test_a_move_on_the_accepted_side_says_what_it_keeps(self):
        text = move_text(P(activity=1.0), self.m)
        self.assertEqual(
            text, "The position turns on activity. This move keeps its activity, as the accepted moves do."
        )

    def test_the_best_move_is_named_where_it_is_stronger(self):
        text = move_text(P(activity=-1.0), self.m, best=P(activity=1.0))
        self.assertTrue(text.endswith("The best move is stronger on activity."), text)

    def test_no_text_without_a_usable_criterion(self):
        m = measure([P()], [P()])
        self.assertEqual(move_text(P(), m), "")


class TacticTest(unittest.TestCase):
    def test_a_mate_is_named(self):
        self.assertEqual(tactic_text(0, mate_in=3), "A tactic decides it: mate in 3.")

    def test_a_gain_or_loss_is_stated_from_the_chooser(self):
        self.assertEqual(tactic_text(3), "A tactic decides it: after the exchanges it wins 3 points of material.")
        self.assertEqual(tactic_text(-5), "A tactic decides it: after the exchanges it loses 5 points of material.")

    def test_no_change_gives_no_sentence(self):
        self.assertEqual(tactic_text(0), "")


class ChooserProfileTest(unittest.TestCase):
    def test_the_profile_is_seen_by_the_side_that_moved(self):
        # After 1.e4 the opponent (Black) is to move: the chooser's profile is the negation of Black's.
        after = chess.Board()
        after.push_san("e4")
        from knightly.pillars import profile

        p = profile(after)
        q = chooser_profile(after)
        for c in CRITERIA:
            if p[c] is None:
                self.assertIsNone(q[c])
            else:
                self.assertEqual(q[c], -p[c])


class SpreadTest(unittest.TestCase):
    def test_the_ranking_does_not_depend_on_the_scale_of_a_criterion(self):
        accepted = [P(activity=1.0 + i * 0.1, space=2.0 + i * 0.3) for i in range(4)]
        rejected = [P(activity=-1.0 + i * 0.1, space=0.5 + i * 0.3) for i in range(4)]
        a = measure(accepted, rejected)
        scaled_a = [dict(p, space=p["space"] * 100) for p in accepted]
        scaled_r = [dict(p, space=p["space"] * 100) for p in rejected]
        b = measure(scaled_a, scaled_r)
        self.assertAlmostEqual(a.effect["space"], b.effect["space"])
        self.assertAlmostEqual(a.effect["activity"], b.effect["activity"])

    def test_a_criterion_with_no_spread_is_left_out_of_the_ranking(self):
        accepted = [P(pawns=0.0), P(pawns=0.0), P(pawns=0.0)]
        rejected = [P(pawns=0.0), P(pawns=0.0), P(pawns=0.0)]
        self.assertIsNone(measure(accepted, rejected).effect["pawns"])


if __name__ == "__main__":
    unittest.main()
