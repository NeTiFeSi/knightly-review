import unittest

import chess

from helpers import game_from
from knightly import spread
from knightly.cache import fen_key
from knightly.engine import stopping
from knightly.thresholds import compute


class FakeCache:
    def __init__(self):
        self.d = {}

    def get(self, key, default=None):
        return self.d.get(key, default)

    def set(self, key, value):
        self.d[key] = value


class SpreadTest(unittest.TestCase):
    def test_a_copy_of_a_game_counts_once(self):
        a = game_from(["e2e4", "e7e5"], white=True, id="a")
        copy = game_from(["e2e4", "e7e5"], white=True, id="copy", source="pgn")
        other = game_from(["d2d4", "d7d5"], white=True, id="b")
        self.assertEqual([g.id for g in spread.distinct([a, copy, other])], ["a", "b"])

    def test_the_thresholds_are_saved_and_read_back(self):
        cache = FakeCache()
        t = compute([("middlegame", float(i)) for i in range(12)], k=1.0, floor=1.0)
        spread.save(cache, t)
        back = spread.load(cache)
        self.assertEqual(back, t)
        self.assertIsNone(spread.load(FakeCache()))


if __name__ == "__main__":
    unittest.main()


class CompleteGamesTest(unittest.TestCase):
    """A game is complete when each of its positions has the line of the move it played (what the annotate stage
    writes for it), whatever other games played in the same positions."""

    @staticmethod
    def _annotate(game, have):
        board = chess.Board()
        user = chess.WHITE if game.user_is_white else chess.BLACK
        for ply, move in enumerate(game.moves):
            key = (fen_key(board.fen()), ply, spread.MINE if board.turn == user else spread.OPPONENTS)
            row = have.setdefault(key, (20, {"criterion": stopping.VERSION, "lines": {}}))
            row[1]["lines"][move] = {}
            board.push_uci(move)

    def test_a_game_is_complete_with_its_own_moves_whatever_the_others_played(self):
        newer = game_from(["e2e4", "e7e5", "g1f3"], white=True)
        older = game_from(["d2d4", "d7d5", "c2c4"], white=True)  # 1.d4 from the same start position
        have: dict = {}
        self._annotate(newer, have)  # newest first: the older game is not annotated yet
        self.assertEqual(spread.complete_games([newer, older], have), [newer])
        self._annotate(older, have)
        self.assertEqual(spread.complete_games([newer, older], have), [newer, older])

    def test_a_missing_line_for_the_games_own_move_makes_it_incomplete(self):
        game = game_from(["e2e4", "e7e5", "g1f3"], white=True)
        have: dict = {}
        self._annotate(game, have)
        b = chess.Board()
        b.push_uci("e2e4")
        del have[(fen_key(b.fen()), 1, spread.OPPONENTS)]  # the opponent's 1...e5 has no line
        self.assertEqual(spread.complete_games([game], have), [])
