import unittest

import chess
import chess.engine
from knightly.winpct import Eval, of_game_over


class WinPct(unittest.TestCase):
    def test_lichess_formula(self):
        self.assertAlmostEqual(Eval(cp=0).win(chess.WHITE), 50.0)
        self.assertAlmostEqual(Eval(cp=100).win(chess.WHITE), 59.10, places=1)
        self.assertAlmostEqual(Eval(cp=-300).win(chess.WHITE), 24.89, places=1)

    def test_the_two_sides_add_up(self):
        for cp in (-700, -35, 0, 120, 999):
            self.assertAlmostEqual(Eval(cp=cp).win(chess.WHITE) + Eval(cp=cp).win(chess.BLACK), 100)

    def test_clamped(self):
        self.assertEqual(Eval(cp=5000).win(chess.WHITE), Eval(cp=1000).win(chess.WHITE))

    def test_mates(self):
        e = Eval.of(chess.engine.PovScore(chess.engine.Mate(3), chess.BLACK))
        self.assertEqual(e.mate_for(chess.BLACK), 3)
        self.assertIsNone(e.mate_for(chess.WHITE))
        self.assertEqual((e.win(chess.BLACK), e.win(chess.WHITE)), (100, 0))

    def test_mate_on_the_board(self):
        b = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
        e = of_game_over(b)
        self.assertEqual(e.mate_for(chess.BLACK), 0)
        self.assertIsNone(e.pov())

    def test_stalemate(self):
        self.assertEqual(of_game_over(chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")).win(chess.WHITE), 50)


if __name__ == "__main__":
    unittest.main()
