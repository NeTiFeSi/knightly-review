import unittest

import chess
from knightly.quiet import is_forcing


class Forcing(unittest.TestCase):
    def check(self, fen, san, expected):
        board = chess.Board(fen)
        self.assertEqual(is_forcing(board, board.parse_san(san)), expected)

    def test_quiet(self):
        self.check(chess.STARTING_FEN, "e4", False)

    def test_check(self):
        self.check("4k3/8/8/8/8/8/8/R5K1 w - - 0 1", "Ra8+", True)

    def test_capture(self):
        self.check("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1", "exd5", True)

    def test_promotion(self):
        self.check("8/P7/8/8/4k3/8/8/6K1 w - - 0 1", "a8=N", True)

    def test_fork_of_defended_rooks(self):
        self.check("2r1r2k/6pp/8/8/4N3/8/8/6K1 w - - 0 1", "Nd6", True)

    def test_an_undefended_piece(self):
        self.check("7k/8/8/1n6/8/8/8/2R3K1 w - - 0 1", "Rb1", True)

    def test_a_defended_piece_of_the_same_value(self):
        self.check("7k/8/2p5/3n4/8/8/8/2N3K1 w - - 0 1", "Nb3", False)

    def test_a_pawn(self):
        self.check("7k/8/8/1p6/8/8/8/2R3K1 w - - 0 1", "Rb1", False)

    def test_discovered(self):
        self.check("3q3k/8/8/8/3B4/8/8/3R2K1 w - - 0 1", "Bf2", True)

    def test_an_attack_that_was_already_there(self):
        self.check("7k/8/8/1n6/8/8/P7/1R4K1 w - - 0 1", "a3", False)


if __name__ == "__main__":
    unittest.main()
