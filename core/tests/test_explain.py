"""The `[%why]` text of each move of a card (explain.py): two lines compared, tactics told by the pieces."""

import unittest

import chess
from helpers import WHITE_MATES, S
from knightly.explain import card_texts
from knightly.model import CardSpec, Choice


def ch(move: str, score, *pv: str) -> Choice:
    return Choice(move=move, nag=0, score=score, pv=(move, *pv))


def card(played: Choice, *alternatives: Choice) -> CardSpec:
    return CardSpec(fen_key="", ply=0, played=played, alternatives=list(alternatives), loss=1.0)


class TwoLinesTest(unittest.TestCase):
    def setUp(self):
        self.best = ch("e2e4", S(30, 300, 500, 200), "e7e5", "g1f3", "b8c6")
        self.other = ch("a2a3", S(-20, 200, 500, 300), "e7e5", "b2b4", "d7d5")
        self.played = ch("h2h4", S(-40, 150, 500, 350), "e7e5", "g2g3", "d7d5")
        self.texts = card_texts(chess.Board(), card(self.played, self.best, self.other))

    def test_a_move_that_is_not_the_best_is_compared_with_the_best(self):
        self.assertTrue(self.texts["a2a3"].startswith("Compared with e4: "), self.texts["a2a3"])
        self.assertTrue(self.texts["h2h4"].startswith("Compared with e4: "), self.texts["h2h4"])

    def test_the_best_move_is_compared_with_the_move_played(self):
        self.assertTrue(self.texts["e2e4"].startswith("Compared with h4: "), self.texts["e2e4"])

    def test_the_counts_are_stated_with_both_numbers(self):
        # After a3 e5 b4 d5 against e4 e5 Nf3 Nc6: White has fewer legal moves.
        self.assertIn("legal moves after a3", self.texts["a2a3"])

    def test_when_the_played_move_is_the_best_the_best_is_compared_with_the_next_one(self):
        texts = card_texts(chess.Board(), card(self.best, self.other, self.played))
        self.assertTrue(texts["e2e4"].startswith("Compared with a3: "), texts["e2e4"])


class TacticTest(unittest.TestCase):
    def test_a_hanging_piece_is_named(self):
        # Bh6?? and the bishop on f8 (or the knight on g8) takes it: nothing takes back.
        root = chess.Board("rnbqkbnr/pppppp1p/6p1/8/8/3P4/PPP1PPPP/RNBQKBNR w KQkq - 0 1")
        texts = card_texts(root, card(ch("c1h6", S(-300, 20, 80, 900), "f8h6"), ch("e2e4", S(30, 300, 500, 200))))
        self.assertEqual(texts["c1h6"], "A tactic decides it: after the exchanges Bh6 loses a bishop.")

    def test_a_mate_against_on_a_normal_card_is_named(self):
        # Black to move; the alternative Nf6 walks into Qxf7# (the card is not about the mate: the move played is not
        # mated). Its own text names the mate.
        root = chess.Board()
        for s in ["e4", "e5", "Qh5", "Nc6", "Bc4"]:
            root.push_san(s)
        texts = card_texts(root, card(ch("g7g6", S(-30, 200, 500, 300)), ch("g8f6", WHITE_MATES, "h5f7")))
        self.assertEqual(texts["g8f6"], "A tactic decides it: after Nf6 you are mated in 1.")

    def test_a_card_with_one_move_has_nothing_to_compare(self):
        self.assertEqual(card_texts(chess.Board(), card(ch("e2e4", S(30, 300, 500, 200)))), {"e2e4": ""})


if __name__ == "__main__":
    unittest.main()
