"""The sentences of an explanation (why.py): pieces named, the answer, material, motifs. Exact texts."""

import unittest

import chess
from knightly import why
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
        self.assertEqual(tactic_text("Bh6", {}, {B: 1}), "Bh6 loses a bishop.")
        self.assertEqual(
            tactic_text("Bxf7+", {P: 1}, {B: 1}),
            "Bxf7+ loses a bishop for a pawn.",
        )
        self.assertEqual(tactic_text("Nxe5", {P: 3}, {}), "Nxe5 wins 3 pawns.")

    def test_a_mate_is_named_from_the_movers_side(self):
        self.assertEqual(tactic_text("Qxf7#", {}, {}, 1), "Qxf7# mates in 1.")
        self.assertEqual(tactic_text("Nf6", {}, {}, -1), "After Nf6 you are mated in 1.")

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
            gain_text("Kxe3", {R: 1}, {P: 1}, exchanges=True), "After the exchanges, Kxe3 wins a rook for a pawn."
        )
        self.assertEqual(gain_text("a3", {}, {}, exchanges=False), "")

    def test_a_recapture(self):
        self.assertEqual(recapture_text("Kxf6", "f6"), "Kxf6 recaptures on f6.")


class MotifTextTest(unittest.TestCase):
    def test_only_the_motifs_a_reader_sees(self):
        self.assertEqual(motif_text("fork"), "The idea: a fork.")
        self.assertEqual(motif_text("quiet-move"), "")


class NewSentencesTest(unittest.TestCase):
    def test_the_captures_of_a_line(self):
        steps = [("Rxe4+", True, chess.BISHOP), ("dxe4", False, chess.ROOK), ("Kxg6", True, chess.ROOK)]
        self.assertEqual(
            why.captures_text("Qc3", steps),
            "After Qc3, Rxe4+ takes your bishop, dxe4 takes a rook and Kxg6 takes your rook.",
        )

    def test_a_missed_gain(self):
        self.assertEqual(
            why.misses_text("Bg4", "Bxe6+", "Bxe6+ wins a knight and a pawn."),
            "Bg4 misses Bxe6+, which wins a knight and a pawn.",
        )
        self.assertEqual(
            why.misses_text("a3", "Rxe4+", "After the exchanges, Rxe4+ wins a bishop."),
            "a3 misses Rxe4+, which wins a bishop after the exchanges.",
        )
        self.assertEqual(
            why.misses_text("Bg4", "Nxe5", "After the exchanges, Nxe5 wins a pawn: it forks the rooks on a8 and h8."),
            "Bg4 misses Nxe5, which wins a pawn after the exchanges: it forks the rooks on a8 and h8.",
        )

    def test_a_fork(self):
        self.assertEqual(
            why.fork_text([(chess.KING, "g8"), (chess.KNIGHT, "d7")]), "it forks the king and the knight on d7"
        )
        self.assertEqual(
            why.fork_text([(chess.BISHOP, "d6"), (chess.BISHOP, "b7")]), "it forks the bishops on d6 and b7"
        )

    def test_the_state(self):
        self.assertEqual(why.state_text("draw", "losing"), "The game was a draw; now you are losing.")


if __name__ == "__main__":
    unittest.main()
