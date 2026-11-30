"""The `[%why]` text of each move of a card (explain.py), on a card built by hand from the start position."""

import unittest

import chess
from knightly.explain import MIN_PLIES, card_texts
from knightly.model import CardSpec, Choice, Score
from knightly.select import GOOD


def chain(moves: list[str]) -> Choice:
    """A line of moves as nested children: the first move is the root of the chain."""
    node = None
    for uci in reversed(moves):
        node = Choice(move=uci, nag=0, score=Score(cp=0), children=[node] if node else [])
    assert node is not None
    return node


def card(accepted_depth: int) -> CardSpec:
    tree = ["e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "d2d3"][:accepted_depth - 1]
    accepted = Choice(move="e2e4", nag=GOOD, score=Score(cp=20))
    if tree:
        accepted.children = [chain(tree)]
    rejected = Choice(move="a2a3", nag=0, score=Score(cp=-50), pv=("a2a3", "a7a6", "b2b3", "b7b6", "c2c3", "c7c6"))
    played = Choice(move="h2h4", nag=0, score=Score(cp=-40), pv=("h2h4", "h7h5", "g2g3", "g7g6"))
    return CardSpec(fen_key="", ply=0, played=played, alternatives=[accepted, rejected], loss=1.0)


class CardTextsTest(unittest.TestCase):
    def test_every_move_of_the_card_gets_a_text(self):
        texts = card_texts(chess.Board(), card(accepted_depth=6))
        self.assertEqual(set(texts), {"e2e4", "a2a3", "h2h4"})
        for text in texts.values():
            self.assertIsInstance(text, str)

    def test_a_deep_enough_card_compares_the_criteria(self):
        texts = card_texts(chess.Board(), card(accepted_depth=6))
        self.assertTrue(texts["a2a3"].startswith("The position turns on "), texts["a2a3"])
        self.assertIn("The position turns on", texts["h2h4"])

    def test_a_shallow_card_says_nothing_about_the_criteria(self):
        # The accepted tree is one ply deep: the common cut is below MIN_PLIES, so only tactics would be named.
        self.assertLess(1, MIN_PLIES)
        texts = card_texts(chess.Board(), card(accepted_depth=1))
        self.assertEqual(texts, {"e2e4": "", "a2a3": "", "h2h4": ""})


if __name__ == "__main__":
    unittest.main()
