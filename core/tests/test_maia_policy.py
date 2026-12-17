import importlib.util
import unittest

import chess
from knightly.engine import maia


class Policy(unittest.TestCase):
    def test_history_oldest_first(self):
        b = chess.Board()
        for u in ("e2e4", "e7e5", "g1f3"):
            b.push_uci(u)
        h = maia.history_of(b)
        self.assertEqual(len(h), 4)
        self.assertEqual(h[0].fen(), chess.STARTING_FEN)
        self.assertEqual(h[-1].fen(), b.fen())
        self.assertEqual(len(b.move_stack), 3)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "needs numpy")
    def test_policy_is_over_the_legal_moves_at_both_ratings(self):
        import numpy as np

        seen = {}
        board = chess.Board()
        favourite = maia.move_index(board, "d2d4")

        class Session:
            def run(self, _names, feed):
                seen.update(feed)
                logits = np.zeros((1, len(maia.MOVES)), dtype=np.float32)
                logits[0, favourite] = 5
                return [logits]

        m = object.__new__(maia.OnnxMaia)
        m.session = Session()
        out = m.policy(board, 900, 2100)
        self.assertEqual(out[0][0], chess.Move.from_uci("d2d4"))
        self.assertEqual({mv for mv, _ in out}, set(board.legal_moves))
        self.assertAlmostEqual(sum(p for _, p in out), 1)
        self.assertEqual((seen["self_elo"][0], seen["oppo_elo"][0]), (900, 2100))


if __name__ == "__main__":
    unittest.main()
