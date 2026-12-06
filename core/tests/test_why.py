"""The sentences of an explanation (why.py): pieces named, two lines compared in counts. Exact texts."""

import unittest

import chess
from knightly.pillars import Counts
from knightly.why import LineFacts, compare_text, pieces_text, tactic_text

N, B, P, Q, R = chess.KNIGHT, chess.BISHOP, chess.PAWN, chess.QUEEN, chess.ROOK


def facts(balance=None, mobility=30, space=5, weak=0, given=0, received=0, mate=None) -> LineFacts:
    return LineFacts(balance or {}, Counts({}, mobility, space, weak), given, received, mate)


class PiecesTest(unittest.TestCase):
    def test_pieces_are_named_most_valuable_first(self):
        self.assertEqual(pieces_text({P: 2, N: 1}), "a knight and 2 pawns")
        self.assertEqual(pieces_text({P: 1, Q: 1, R: 1}), "a queen, a rook and a pawn")
        self.assertEqual(pieces_text({B: 1}), "a bishop")
        self.assertEqual(pieces_text({}), "")


class TacticTextTest(unittest.TestCase):
    def test_the_pieces_lost_and_won_are_named(self):
        self.assertEqual(tactic_text("Bh6", {}, {B: 1}), "A tactic decides it: after the exchanges Bh6 loses a bishop.")
        self.assertEqual(
            tactic_text("Bxf7+", {P: 1}, {B: 1}),
            "A tactic decides it: after the exchanges Bxf7+ loses a bishop and wins a pawn.",
        )
        self.assertEqual(tactic_text("Nxe5", {P: 3}, {}), "A tactic decides it: after the exchanges Nxe5 wins 3 pawns.")

    def test_a_mate_is_named_from_the_movers_side(self):
        self.assertEqual(tactic_text("Qxf7#", {}, {}, 1), "A tactic decides it: Qxf7# mates in 1.")
        self.assertEqual(tactic_text("Nf6", {}, {}, -1), "A tactic decides it: after Nf6 you are mated in 1.")

    def test_no_change_gives_no_sentence(self):
        self.assertEqual(tactic_text("e4", {}, {}), "")


class CompareTextTest(unittest.TestCase):
    def test_material_first_then_the_next_count_that_differs(self):
        text = compare_text("Bf4", "Nc3", facts({N: -1}, mobility=24), facts(mobility=31))
        self.assertEqual(
            text, "Compared with Nc3: Bf4 ends a knight down; you have 24 legal moves after Bf4, 31 after Nc3."
        )

    def test_at_most_two_differences(self):
        text = compare_text("a3", "e4", facts(mobility=20, weak=1, space=0), facts(mobility=30, weak=0, space=5))
        self.assertEqual(
            text,
            "Compared with e4: you have 20 legal moves after a3, 30 after e4; you have 1 weak pawn after a3, 0 after e4.",
        )

    def test_checks_received_come_before_mobility(self):
        text = compare_text("Kf1", "O-O", facts(received=3, mobility=30), facts(received=0, mobility=28))
        self.assertTrue(text.startswith("Compared with O-O: you face 3 checks after Kf1, 0 after O-O;"), text)

    def test_up_and_down_together(self):
        text = compare_text("Rxb7", "Rb1", facts({R: -1, P: 1}), facts())
        self.assertEqual(text, "Compared with Rb1: Rxb7 ends a rook down and a pawn up.")

    def test_a_mate_on_the_other_line_comes_first(self):
        text = compare_text("Nf3", "Qh5", facts(mobility=30), facts(mobility=31, mate=2))
        self.assertTrue(text.startswith("Compared with Qh5: Qh5 mates in 2;"), text)

    def test_nothing_differs_gives_no_sentence(self):
        self.assertEqual(compare_text("a3", "h3", facts(), facts()), "")


if __name__ == "__main__":
    unittest.main()
