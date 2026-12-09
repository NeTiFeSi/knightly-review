"""The sentences of an explanation (why.py): pieces named, the answer, material, motifs. Exact texts."""

import unittest

import chess
from knightly.why import gain_text, motif_text, pieces_text, recapture_text, reply_text, tactic_text

N, B, P, Q, R = chess.KNIGHT, chess.BISHOP, chess.PAWN, chess.QUEEN, chess.ROOK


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


class ReplyTextTest(unittest.TestCase):
    def test_what_the_answer_does(self):
        self.assertEqual(reply_text("a3", "dxc4", taken=P), "After a3, the opponent answers dxc4, taking your pawn.")
        self.assertEqual(
            reply_text("Kd1", "Qg5+", check=True, attacked=(R, "g1")),
            "After Kd1, the opponent answers Qg5+, with check and attacking your rook on g1.",
        )

    def test_a_quiet_answer_gives_no_sentence(self):
        self.assertEqual(reply_text("a3", "d5"), "")


class GainTextTest(unittest.TestCase):
    def test_what_a_move_wins_and_loses(self):
        self.assertEqual(gain_text("Qxe4", {B: 1}, {}, exchanges=False), "Qxe4 wins a bishop.")
        self.assertEqual(
            gain_text("Kxe3", {R: 1}, {P: 1}, exchanges=True), "After the exchanges, Kxe3 wins a rook and loses a pawn."
        )
        self.assertEqual(gain_text("a3", {}, {}, exchanges=False), "")

    def test_a_recapture(self):
        self.assertEqual(recapture_text("Kxf6", "f6"), "Kxf6 recaptures on f6.")


class MotifTextTest(unittest.TestCase):
    def test_only_the_motifs_a_reader_sees(self):
        self.assertEqual(motif_text("fork"), "The idea: a fork.")
        self.assertEqual(motif_text("quiet-move"), "")


if __name__ == "__main__":
    unittest.main()
