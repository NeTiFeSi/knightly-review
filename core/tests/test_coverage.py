import unittest

import chess
from helpers import game_from
from knightly import coverage
from knightly.cache import fen_key
from knightly.engine import stopping


class DistinctTest(unittest.TestCase):
    def test_a_copy_of_a_game_counts_once(self):
        a = game_from(["e2e4", "e7e5"], white=True, id="a")
        copy = game_from(["e2e4", "e7e5"], white=True, id="copy", source="pgn")
        other = game_from(["d2d4", "d7d5"], white=True, id="b")
        self.assertEqual([g.id for g in coverage.distinct([a, copy, other])], ["a", "b"])


class CompleteGamesTest(unittest.TestCase):
    """A game is complete when each of its positions has the line of the move it played (what the annotate stage
    writes for it), whatever other games played in the same positions."""

    @staticmethod
    def _annotate(game, have):
        board = chess.Board()
        user = chess.WHITE if game.user_is_white else chess.BLACK
        for ply, move in enumerate(game.moves):
            key = (fen_key(board.fen()), ply, coverage.MINE if board.turn == user else coverage.OPPONENTS)
            row = have.setdefault(key, (20, {"criterion": stopping.VERSION, "lines": {}}))
            row[1]["lines"][move] = {}
            board.push_uci(move)

    def test_a_game_is_complete_with_its_own_moves_whatever_the_others_played(self):
        newer = game_from(["e2e4", "e7e5", "g1f3"], white=True)
        older = game_from(["d2d4", "d7d5", "c2c4"], white=True)  # 1.d4 from the same start position
        have: dict = {}
        self._annotate(newer, have)  # newest first: the older game is not annotated yet
        self.assertEqual(coverage.complete_games([newer, older], have), [newer])
        self._annotate(older, have)
        self.assertEqual(coverage.complete_games([newer, older], have), [newer, older])

    def test_a_missing_line_for_the_games_own_move_makes_it_incomplete(self):
        game = game_from(["e2e4", "e7e5", "g1f3"], white=True)
        have: dict = {}
        self._annotate(game, have)
        b = chess.Board()
        b.push_uci("e2e4")
        del have[(fen_key(b.fen()), 1, coverage.OPPONENTS)]  # the opponent's 1...e5 has no line
        self.assertEqual(coverage.complete_games([game], have), [])


if __name__ == "__main__":
    unittest.main()
