"""The `[%why]` texts of a card about a forced mate (mates.py): attack, defence and lost positions. Exact texts."""

import unittest

import chess
from helpers import S
from knightly.explain import card_texts as explain_texts
from knightly.mates import card_texts, outlook
from knightly.model import CardSpec, Choice, Score


def ch(move: str, score, *pv: str) -> Choice:
    return Choice(move=move, nag=0, score=score, pv=(move, *pv))


def card(played: Choice, *alternatives: Choice) -> CardSpec:
    return CardSpec(fen_key="", ply=0, played=played, alternatives=list(alternatives), loss=1.0)


def white_mates(n: int) -> Score:
    return Score(mate=n, wdl=(1000, 0, 0))


def black_mates(n: int) -> Score:
    return Score(mate=-n, wdl=(0, 0, 1000))


def board(*sans: str) -> chess.Board:
    b = chess.Board()
    for s in sans:
        b.push_san(s)
    return b


SCHOLAR = ("e4", "e5", "Qh5", "Nc6", "Bc4", "Nf6")  # White to move: Qxf7# mates


class OutlookTest(unittest.TestCase):
    def test_wdl_buckets_from_the_movers_side(self):
        root = chess.Board()
        cases = {
            (950, 50, 0): "crushing",
            (600, 300, 100): "better",
            (300, 650, 50): "better",  # 25 points more wins than losses
            (100, 800, 100): "drawish",
            (450, 100, 450): "level",
            (50, 650, 300): "worse",
            (0, 400, 600): "lost",
        }
        for wdl, expected in cases.items():
            self.assertEqual(outlook(ch("e2e4", Score(wdl=wdl)), root), expected, wdl)

    def test_black_reads_the_wdl_the_other_way(self):
        self.assertEqual(outlook(ch("e7e5", Score(wdl=(0, 50, 950))), board("e4")), "crushing")

    def test_mates_and_draws(self):
        self.assertEqual(outlook(ch("h5f7", white_mates(1)), board(*SCHOLAR)), "mate")
        self.assertEqual(outlook(ch("d2d3", black_mates(4)), board(*SCHOLAR)), "mated")
        stalemate = chess.Board("k7/8/1K6/8/8/8/8/2Q5 w - - 0 1")
        self.assertEqual(outlook(ch("c1c7", Score(cp=0, wdl=(0, 1000, 0))), stalemate), "drawn")

    def test_a_third_repetition_is_a_draw_when_the_moves_are_known(self):
        root = board("Nf3", "Nf6", "Ng1", "Ng8", "Nf3", "Nf6", "Ng1")
        self.assertEqual(outlook(ch("f6g8", S(0, 100, 800, 100)), root), "drawn")
        self.assertEqual(outlook(ch("f6g8", S(0, 100, 800, 100)), chess.Board(root.fen())), "drawish")


class AttackTest(unittest.TestCase):
    def setUp(self):
        self.root = board(*SCHOLAR)

    def texts(self, played: Choice, *alternatives: Choice) -> dict[str, str]:
        out = card_texts(self.root, card(played, *alternatives))
        assert out is not None
        return out

    def test_the_fastest_mate(self):
        texts = self.texts(ch("d2d3", black_mates(3)), ch("h5f7", white_mates(1)))
        self.assertEqual(texts["h5f7"], "Qxf7# is checkmate: the game is over.")

    def test_a_slower_mate_is_told_against_the_fastest(self):
        texts = self.texts(ch("c4f7", white_mates(4)), ch("h5f7", white_mates(1)))
        self.assertEqual(
            texts["c4f7"],
            "Bxf7+ still forces mate, but slowly: mate in 4, where Qxf7# is checkmate. The win is not in danger, but "
            "the shorter way leaves your opponent fewer chances.",
        )

    def test_a_fastest_mate_longer_than_one(self):
        texts = self.texts(ch("c4f7", white_mates(3)), ch("h5e5", S(300, 800, 150, 50)))
        self.assertEqual(
            texts["c4f7"], "Bxf7+ is the fastest way to win: it forces mate in 3, whatever your opponent plays."
        )
        self.assertEqual(
            texts["h5e5"],
            "You had a forced mate (Bxf7+ forces mate in 3). After Qxe5+ you keep the advantage, but the win is no "
            "longer certain.",
        )

    def test_each_outlook_after_the_mate_slips(self):
        mate = ch("h5f7", white_mates(1))
        lead = "You had a forced mate (Qxf7# is checkmate). After d3 "
        cases = {
            (950, 50, 0): "you still have a crushing advantage, but no forced win any more: the way to victory is no "
            "longer clear.",
            (100, 800, 100): "your opponent gets real chances to hold the draw.",
            (450, 100, 450): "the game is balanced again: either side can win it.",
            (50, 650, 300): "your opponent is now the better side.",
            (0, 300, 700): "your opponent has a winning advantage.",
        }
        for wdl, end in cases.items():
            self.assertEqual(self.texts(ch("d2d3", Score(wdl=wdl)), mate)["d2d3"], lead + end, wdl)

    def test_a_move_that_lets_the_opponent_mate(self):
        texts = self.texts(ch("d2d3", black_mates(1)), ch("h5f7", white_mates(1)))
        self.assertEqual(
            texts["d2d3"],
            "You had a forced mate (Qxf7# is checkmate). After d3 the tables turn: your opponent mates in 1.",
        )
        texts = self.texts(ch("d2d3", black_mates(5)), ch("h5f7", white_mates(1)))
        self.assertTrue(texts["d2d3"].endswith("your opponent has a forced mate in 5."), texts["d2d3"])

    def test_a_stalemate_throws_the_win_away(self):
        root = chess.Board("k7/8/1K6/8/8/8/8/2Q5 w - - 0 1")
        texts = card_texts(root, card(ch("c1c7", Score(cp=0, wdl=(0, 1000, 0))), ch("c1c8", white_mates(1))))
        assert texts is not None
        self.assertEqual(
            texts["c1c7"],
            "You had a forced mate (Qc8# is checkmate). After Qc7 the game is a draw: your opponent has no legal move "
            "but is not in check (stalemate).",
        )

    def test_explain_uses_these_texts_for_a_mate_card(self):
        texts = explain_texts(self.root, card(ch("d2d3", S(50, 400, 400, 200)), ch("h5f7", white_mates(1))))
        self.assertEqual(texts["h5f7"], "Qxf7# is checkmate: the game is over.")
        self.assertTrue(texts["d2d3"].startswith("You had a forced mate"), texts["d2d3"])


class DefenceTest(unittest.TestCase):
    def setUp(self):
        self.root = board("e4", "e5", "Qh5", "Nc6", "Bc4")  # Black to move; Nf6?? allows Qxf7#

    def test_the_mated_move_and_the_moves_that_avoid_it(self):
        texts = card_texts(
            self.root,
            card(
                ch("g8f6", white_mates(1), "h5f7"),
                ch("g7g6", S(-30, 450, 100, 450)),
                ch("d8e7", S(-20, 300, 650, 50)),
            ),
        )
        assert texts is not None
        self.assertEqual(texts["g8f6"], "Nf6 allows checkmate: Qxf7# ends the game.")
        self.assertEqual(
            texts["g7g6"], "g6 avoids the forced mate that Nf6 allows (mate in 1), and the game stays balanced."
        )
        self.assertEqual(
            texts["d8e7"],
            "Qe7 avoids the forced mate that Nf6 allows (mate in 1), but your opponent is still the better side.",
        )

    def test_a_longer_mate_against(self):
        texts = card_texts(self.root, card(ch("g8f6", white_mates(4)), ch("g7g6", S(-30, 200, 500, 300))))
        assert texts is not None
        self.assertEqual(
            texts["g8f6"],
            "After Nf6 your opponent has a forced mate in 4: whatever you play, they mate if they find the moves.",
        )

    def test_a_normal_card_is_not_a_mate_card(self):
        self.assertIsNone(
            card_texts(self.root, card(ch("g7g6", S(-30, 200, 500, 300)), ch("d8e7", S(-20, 300, 650, 50))))
        )


class LostTest(unittest.TestCase):
    def test_the_longest_defence(self):
        root = board("e4", "e5", "Qh5", "Nc6", "Bc4")
        texts = card_texts(
            root, card(ch("g8f6", white_mates(1)), ch("g7g6", white_mates(5)), ch("d8e7", white_mates(3)))
        )
        assert texts is not None
        self.assertEqual(
            texts["g7g6"],
            "Every move here loses to a forced mate. g6 holds out the longest: mate in 5, and your opponent still has "
            "to find every move.",
        )
        self.assertEqual(
            texts["d8e7"],
            "After Qe7 you are mated in 3. Every move loses to a forced mate, but g6 holds out longer: mate in 5.",
        )


if __name__ == "__main__":
    unittest.main()
