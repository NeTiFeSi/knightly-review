"""The `[%why]` text of each move of a card (explain.py), on a card built by hand from the start position."""

import unittest

import chess
from knightly.engine.stopping import TREE_VERSION
from knightly.explain import MIN_PLIES, cached_best_pv, card_texts
from knightly.model import CardSpec, Choice, Eval, Line, Score
from knightly.select import GOOD


def chain(moves: list[str]) -> Choice:
    """A line of moves as nested children: the first move is the root of the chain."""
    node = None
    for uci in reversed(moves):
        node = Choice(move=uci, nag=0, score=Score(cp=0), children=[node] if node else [])
    assert node is not None
    return node


def card(accepted_depth: int) -> CardSpec:
    tree = ["e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "d2d3"][: accepted_depth - 1]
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


class FakeCache:
    """Only what `cached_best_pv` reads: a full search and a probe, per position."""

    def __init__(self, full=None, tree=None):
        self.full, self.tree, self.asked = full or {}, tree or {}, []

    def get_eval(self, key, min_effort=0):
        self.asked.append(("eval", key))
        return self.full.get(key)

    def get_tree_eval(self, key, version):
        self.asked.append(("tree", key, version))
        return self.tree.get(key)


def probe_json(moves):
    return Eval(depth=13, lines=[Line(Score(cp=0), list(moves))]).to_json() | {"ask": [], "nodes": 1}


class CachedPvTest(unittest.TestCase):
    def test_the_full_search_is_read_first_then_the_probe(self):
        board = chess.Board()
        from knightly.cache import fen_key

        full = Eval(depth=13, lines=[Line(Score(cp=0), ["e2e4", "e7e5"])])
        cache = FakeCache(full={fen_key(board.fen()): full}, tree={fen_key(board.fen()): probe_json(["d2d4"])})
        self.assertEqual(cached_best_pv(cache, board, 13), ("e2e4", "e7e5"))
        self.assertEqual([a[0] for a in cache.asked], ["eval"])  # the probe was not needed

    def test_the_probe_is_used_when_no_full_search_is_cached(self):
        from knightly.cache import fen_key

        board = chess.Board()
        cache = FakeCache(tree={fen_key(board.fen()): probe_json(["d2d4", "d7d5"])})
        self.assertEqual(cached_best_pv(cache, board, 13), ("d2d4", "d7d5"))
        self.assertIn(("tree", fen_key(board.fen()), TREE_VERSION), cache.asked)

    def test_nothing_cached_gives_no_line(self):
        self.assertEqual(cached_best_pv(FakeCache(), chess.Board(), 13), ())


class AcceptedLineTest(unittest.TestCase):
    def test_an_accepted_line_that_ends_goes_on_along_the_cached_line(self):
        # The accepted move has no tree below it: without a cached line the cut is 1 ply and nothing is compared.
        self.assertEqual(card_texts(chess.Board(), card(accepted_depth=1)), {"e2e4": "", "a2a3": "", "h2h4": ""})
        continuation = ("e7e5", "g1f3", "b8c6", "f1c4", "g8f6")

        def pv_of(board):
            return (
                continuation
                if board.fen() == chess.Board("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1").fen()
                else ()
            )

        texts = card_texts(chess.Board(), card(accepted_depth=1), pv_of)
        self.assertTrue(texts["e2e4"].startswith("The position turns on "), texts["e2e4"])


if __name__ == "__main__":
    unittest.main()
