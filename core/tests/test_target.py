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
        self.assertEqual(target.settles(b, pv, flat(50.0)), 2)  # quiet from 3. Nc3 Qa5: two moves before it

    def test_a_moving_score_is_not_settled(self):
        b = chess.Board()
        scores = iter([50, 55, 60, 65, 70, 75, 75, 75])
        self.assertEqual(
            target.settles(
                b, ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "d2d3", "d7d6"], lambda _b: next(scores)
            ),
            3,  # 75 two plies apart only at the eighth ply: three White moves before plies 7–8
        )

    def test_a_mate_settles_it(self):
        b = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
        self.assertEqual(target.settles(b, ["a1a8"], flat(100.0)), 1)

    def test_the_tactic_ending_on_either_side_counts_the_same(self):
        # 1. e4 d5 2. exd5: the user's capture, then quiet (Nf6, Nc3) / the opponent's recapture, then quiet
        b = chess.Board("rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
        self.assertEqual(target.settles(b, ["e4d5", "g8f6", "b1c3", "f6d5"], flat(50.0)), 1)
        self.assertEqual(target.settles(b, ["e4d5", "d8d5", "b1c3", "d5a5"], flat(50.0)), 1)

    def test_the_opponents_mate_settles_nothing(self):
        b = chess.Board("r5k1/8/8/8/8/8/5PPP/6K1 w - - 0 1")  # 1. Kh1 Ra1#: the user is mated
        self.assertIsNone(target.settles(b, ["g1h1", "a8a1"], flat(0.0)))

    def test_a_line_that_never_settles_gets_the_longest(self):
        b = chess.Board()
        scores = iter(range(0, 100, 5))  # always moving
        pv = "g1f3 g8f6 b1c3 b8c6 e2e3 e7e6 f1e2 f8e7 e1g1 e8g8 d2d3 d7d6 a2a3 a7a6 h2h3 h7h6 b2b3 b7b6".split()
        self.assertEqual(target.settles(b, pv, lambda _b: next(scores)), target.HIGH - target.EXTRA)

    def test_a_short_line_gives_none(self):
        self.assertIsNone(target.settles(chess.Board(), ["e2e4"], flat(50.0)))

    def test_the_target_adds_two_and_stays_in_bounds(self):
        self.assertEqual((target.LOW, target.HIGH, target.EXTRA), (3, 10, 2))


if __name__ == "__main__":
    unittest.main()
