import tempfile
import unittest
from pathlib import Path

import chess
from knightly import database
from knightly.options import Account, Options


class Explorer(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        games = [
            ("me", "a", "1-0", "1. e4 e5 2. Nf3"),
            ("b", "me", "1-0", "1. e4 c5"),
            ("me", "c", "1/2-1/2", "1. d4 d5"),
            ("me", "d", "0-1", "1. Nf3 e5 2. e4"),
        ]
        for i, (white, black, result, moves) in enumerate(games):
            text = f'[White "{white}"]\n[Black "{black}"]\n[Result "{result}"]\n\n{moves} {result}\n'
            (folder / f"game [pgn-{i}].pgn").write_text(text)
        opts = Options(accounts=[Account("pgn", "me")], pgn_dir=str(folder))
        self.index = database.build(opts, None)

    def test_moves_and_results_are_yours(self):
        out = self.index.at(chess.Board())
        self.assertEqual(out["games"], 4)
        e4 = out["moves"][0]
        self.assertEqual((e4["san"], e4["games"], e4["win"], e4["loss"]), ("e4", 2, 1, 1))

    def test_a_position_no_game_reached(self):
        board = chess.Board()
        board.push_san("h4")
        self.assertEqual(self.index.at(board)["games"], 0)

    def test_after_a_move(self):
        board = chess.Board()
        board.push_san("e4")
        self.assertEqual({m["san"] for m in self.index.at(board)["moves"]}, {"e5", "c5"})


if __name__ == "__main__":
    unittest.main()
