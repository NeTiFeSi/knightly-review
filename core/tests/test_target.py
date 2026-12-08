import unittest

import chess
import chess.engine
from knightly import target
from knightly.http import Cancelled
from knightly.model import CardSpec, Choice, Eval, Line, Score


def flat(score):
    return lambda board: (score, [])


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
                b, ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "d2d3", "d7d6"], lambda _b: (next(scores), [])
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
        pv = [
            "g1f3",
            "g8f6",
            "b1c3",
            "b8c6",
            "e2e3",
            "e7e6",
            "f1e2",
            "f8e7",
            "e1g1",
            "e8g8",
            "d2d3",
            "d7d6",
            "a2a3",
            "a7a6",
            "h2h3",
            "h7h6",
            "b2b3",
            "b7b6",
        ]
        self.assertEqual(target.settles(b, pv, lambda _b: (next(scores), [])), target.HIGH - target.EXTRA)

    def test_a_draw_on_the_opponents_move_settles_it_too(self):
        b = chess.Board("7k/8/2b5/8/4P3/8/8/K7 w - - 0 1")  # 1. Kb1 Bxe4+: only the kings and a bishop left
        self.assertEqual(target.settles(b, ["a1b1", "c6e4"], flat(50.0)), 1)

    def test_a_short_line_gives_none(self):
        self.assertIsNone(target.settles(chess.Board(), ["e2e4"], flat(50.0)))

    def test_a_short_line_goes_on_with_the_engines_line(self):
        b = chess.Board()
        # the stored line stops after 1. e4; the quick search's line goes on, quiet
        rest = {1: ["e7e5", "g1f3", "b8c6"]}
        calls = []

        def look(board):
            calls.append(board.ply())
            return 50.0, rest.get(board.ply(), [])

        self.assertEqual(target.settles(b, ["e2e4"], look), 1)
        self.assertEqual(calls, [1, 2, 3])  # past the stored line, on the quick search's

    def test_a_drawn_end_on_the_users_move_settles_it(self):
        b = chess.Board("7k/5Q2/6K1/8/8/8/8/8 w - - 0 1")  # 1. Kh6 stalemates: a draw on the user's move
        self.assertEqual(target.settles(b, ["g6h6"], flat(50.0)), 1)


class WrittenTest(unittest.TestCase):
    def test_reads_the_targets_of_a_note(self):
        pgn = "1. e4 { [%eval 0.3] [%kr 1] [%krt 4] Good. } e5 { [%krt 0]  [%kr 2] } 2. Nf3 { [%kr 3] } *"
        self.assertEqual(target.written(pgn), {1: 4, 2: 0})
        self.assertEqual(target.written(""), {})


class Quick:
    """An analyser whose quick look gives one score everywhere, and no line."""

    def __init__(self, wdl=(500, 0, 500), fail=None):
        self.wdl, self.fail = wdl, fail

    def quick(self, board, depth):
        if self.fail:
            raise self.fail
        return Eval(depth, [Line(Score(wdl=self.wdl), [])])


def card(pv, nag=1):
    pv = list(pv)
    best = Choice(move=pv[0], nag=nag, score=Score(wdl=(900, 50, 50)), pv=tuple(pv))
    mistake = Choice(move="a2a3", nag=4, score=Score(wdl=(100, 100, 800)))
    return CardSpec(fen_key="", ply=0, played=mistake, alternatives=[best], loss=50)


class OfTest(unittest.TestCase):
    QUIET = ("g1f3", "g8f6", "b1c3", "b8c6", "e2e3", "e7e6")

    def test_a_line_quiet_at_once_asks_for_three_moves(self):
        self.assertEqual(target.of(chess.Board(), card(self.QUIET), Quick()), target.LOW)

    def test_a_line_that_never_settles_asks_for_ten(self):
        scores = iter(range(0, 20000, 70))  # 7 win% points a ply

        class Moving(Quick):
            def quick(self, board, depth):
                w = next(scores) % 1000
                return Eval(depth, [Line(Score(wdl=(w, 0, 1000 - w)), [])])

        pv = [
            "g1f3",
            "g8f6",
            "b1c3",
            "b8c6",
            "e2e3",
            "e7e6",
            "f1e2",
            "f8e7",
            "e1g1",
            "e8g8",
            "d2d3",
            "d7d6",
            "a2a3",
            "a7a6",
            "h2h3",
            "h7h6",
            "b2b3",
            "b7b6",
        ]
        self.assertEqual(target.of(chess.Board(), card(pv), Moving()), target.HIGH)

    def test_no_correct_answer_gives_none_and_a_failed_search_nothing(self):
        self.assertEqual(target.of(chess.Board(), card(self.QUIET, nag=4), Quick()), 0)
        # a failed search: nothing written, so a rebuild tries again
        self.assertIsNone(
            target.of(chess.Board(), card(self.QUIET), Quick(fail=chess.engine.EngineError("bad search")))
        )

    def test_a_dead_engine_goes_through(self):
        with self.assertRaises(chess.engine.EngineTerminatedError):
            target.of(chess.Board(), card(self.QUIET), Quick(fail=chess.engine.EngineTerminatedError("engine died")))

    def test_a_cancel_goes_through(self):
        with self.assertRaises(Cancelled):
            target.of(chess.Board(), card(self.QUIET), Quick(fail=Cancelled()))


if __name__ == "__main__":
    unittest.main()
