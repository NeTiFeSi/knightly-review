import unittest

import chess
from knightly import target


def flat(score):
    return lambda board: score


class SettlesTest(unittest.TestCase):
    def test_a_quiet_line_settles_after_the_first_move(self):
        b = chess.Board()
        self.assertEqual(target.settles(b, ["e2e4", "e7e5", "g1f3", "b8c6"], flat(50.0)), 1)

    def test_captures_and_checks_delay_it(self):
        # 1. e4 d5 2. exd5 Qxd5 3. Nc3 Qa5 4. Nf3 Nf6: quiet from White's third move on
        b = chess.Board()
        pv = ["e2e4", "d7d5", "e4d5", "d8d5", "b1c3", "d5a5", "g1f3", "g8f6"]
        self.assertEqual(target.settles(b, pv, flat(50.0)), 3)

    def test_a_moving_score_is_not_settled(self):
        b = chess.Board()
        scores = iter([50, 55, 60, 65, 70, 75, 75, 75])
        self.assertEqual(
            target.settles(
                b, ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "d2d3", "d7d6"], lambda _b: next(scores)
            ),
            4,  # 75 two plies apart only at the eighth ply: White's fourth move
        )

    def test_a_mate_settles_it(self):
        b = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
        self.assertEqual(target.settles(b, ["a1a8"], flat(100.0)), 1)

    def test_a_short_line_gives_none(self):
        self.assertIsNone(target.settles(chess.Board(), ["e2e4"], flat(50.0)))

    def test_the_target_adds_two_and_stays_in_bounds(self):
        self.assertEqual((target.LOW, target.HIGH, target.EXTRA), (3, 10, 2))


if __name__ == "__main__":
    unittest.main()
