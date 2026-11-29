"""The annotate stage, game by game (stages/annotate.annotate_game)."""

import unittest

import chess
from helpers import S, board_at, game_from, score_for
from knightly.cache import fen_key
from knightly.config import Config
from knightly.engine import stopping
from knightly.model import Line
from knightly.stages.annotate import MINE, OPPONENTS, annotate_game, annotated

# 1. e4 e5 2. Nf3 Nc6 3. Bb5 a6
MOVES = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"]


class TwoLines:
    """The annotation's search, scripted per position: `table` fen key → (two lines, why); every other position
    is level, its two lines the moves played there first. Records each search and each deeper one."""

    def __init__(self, table=None):
        self.table = table or {}
        self.searched: list[str] = []
        self.deeper: list[str] = []

    def annotate(self, board, moves=(), deeper=0):
        key = fen_key(board.fen())
        (self.deeper if deeper else self.searched).append(key)
        lines, why = self.table.get(key, (None, "stable"))
        if lines is None:  # level: the moves played there first
            legal = list(dict.fromkeys([*moves, *(m.uci() for m in board.legal_moves)]))[:2]
            lines = [Line(score_for(50), [m], 8) for m in legal]
        return {"lines": lines, "depth": min(l.depth for l in lines), "why": why, "moves": {}}


def run(an, game, have=None):
    have = {} if have is None else have
    rows = []
    n = annotate_game(an, Config(), game, (MINE, OPPONENTS), have, lambda *r: rows.append(r))
    return n, rows, have


class AnnotateGameTest(unittest.TestCase):
    def test_every_move_of_both_sides_last_position_first(self):
        an = TwoLines()
        g = game_from(MOVES, white=True)
        n, rows, have = run(an, g)
        self.assertEqual(n, len(MOVES))
        self.assertEqual([r[1] for r in rows], list(reversed(range(len(MOVES)))))  # last position first
        self.assertEqual({r[2] for r in rows}, {MINE, OPPONENTS})  # White's moves are yours here
        self.assertTrue(all(r[4]["criterion"] == stopping.VERSION for r in rows))
        self.assertEqual(run(an, g, have)[0], 0)  # all annotated: nothing to do

    def test_a_move_outside_the_two_lines_is_worth_the_next_position(self):
        b5 = board_at(MOVES, 4)  # 3. Bb5, White to move
        after = board_at(MOVES, 5)  # after 3. Bb5
        table = {
            fen_key(b5.fen()): ([Line(score_for(60), ["f1c4"], 12), Line(score_for(59), ["d2d4"], 12)], "stable"),
            fen_key(after.fen()): ([Line(score_for(40), ["a7a6"], 14), Line(score_for(39), ["g8f6"], 14)], "stable"),
        }
        an = TwoLines(table)
        _, rows, _ = run(an, game_from(MOVES, white=True))
        row = next(r for r in rows if r[1] == 4)
        line = Line.from_json(row[4]["lines"]["f1b5"])
        self.assertAlmostEqual(line.score.win_pct(), 40)  # the next position's best line, a 20-point loss
        self.assertEqual((line.moves[:2], line.depth), (["f1b5", "a7a6"], 14))
        self.assertEqual(an.deeper, [fen_key(b5.fen()), fen_key(after.fen())])  # 20 points: right on a threshold

    def test_a_loss_near_a_threshold_is_searched_deeper(self):
        b5 = board_at(MOVES, 4)
        after = board_at(MOVES, 5)
        table = {
            fen_key(b5.fen()): ([Line(score_for(60), ["f1c4"], 12), Line(score_for(59), ["d2d4"], 12)], "stable"),
            fen_key(after.fen()): ([Line(score_for(51), ["a7a6"], 14), Line(score_for(50), ["g8f6"], 14)], "stable"),
        }
        an = TwoLines(table)
        run(an, game_from(MOVES, white=True))
        self.assertEqual(an.deeper, [fen_key(b5.fen()), fen_key(after.fen())])  # a 9-point loss: near 10 (and 5)
        an.table[fen_key(after.fen())] = (an.table[fen_key(after.fen())][0], "deepened")
        an.deeper.clear()
        run(an, game_from(MOVES[:5] + ["a7a6"], white=False))  # another game through it: no deeper again
        self.assertEqual(an.deeper, [])

    def test_a_forced_move_is_not_searched_and_passes_the_next_value_back(self):
        moves = ["b1c3", "e7e6", "f2f3", "d8h4", "g2g3", "h4e7"]  # 2...Qh4+ leaves White only 3. g3
        self.assertEqual(board_at(moves, 4).legal_moves.count(), 1)
        qh4, after_g3 = board_at(moves, 3), board_at(moves, 5)
        table = {
            fen_key(qh4.fen()): ([Line(score_for(50), ["g8f6"], 10), Line(score_for(49), ["d7d5"], 10)], "stable"),
            fen_key(after_g3.fen()): ([Line(score_for(55), ["h4e7"], 11), Line(score_for(54), ["h4d8"], 11)], "stable"),
        }
        an = TwoLines(table)
        _, rows, _ = run(an, game_from(moves, white=True))
        self.assertNotIn(4, [r[1] for r in rows])  # the forced 3. g3 gets no annotation
        self.assertNotIn(fen_key(board_at(moves, 4).fen()), an.searched)  # nor a search
        line = Line.from_json(next(r for r in rows if r[1] == 3)[4]["lines"]["d8h4"])
        self.assertAlmostEqual(line.score.win_pct(), 55)  # Qh4+ is worth the position after the forced reply

    def test_moves_from_other_games_add_to_the_same_row(self):
        an = TwoLines()
        have: dict = {}
        g1 = game_from(MOVES, white=True)
        g2 = game_from(MOVES[:5] + ["g8f6"], white=True)
        run(an, g1, have)
        n, _, _ = run(an, g2, have)
        self.assertEqual(n, 1)  # only 3...Nf6 is new
        key = fen_key(board_at(MOVES, 5).fen())
        self.assertEqual(sorted(have[(key, 5, OPPONENTS)][1]["lines"]), ["a7a6", "g8f6"])
        self.assertTrue(annotated(have[(key, 5, OPPONENTS)], {"a7a6", "g8f6"}))

    def test_an_annotation_of_another_rule_is_made_again(self):
        an = TwoLines()
        g = game_from(MOVES, white=True)
        _, _, have = run(an, g)
        for k, (d, data) in list(have.items()):
            have[k] = (d, {**data, "criterion": stopping.VERSION - 1})
        self.assertEqual(run(an, g, have)[0], len(MOVES))

    def test_the_game_end_is_worth_its_result(self):
        mate = ["f2f3", "e7e5", "g2g4", "d8h4"]  # the fool's mate: 2...Qh4#
        b = board_at(mate, 3)
        table = {
            fen_key(b.fen()): ([Line(S(0, 0, 1000, 0), ["e5e4"], 9), Line(S(0, 0, 1000, 0), ["d7d6"], 9)], "stable")
        }
        an = TwoLines(table)
        _, rows, _ = run(an, game_from(mate, white=True))
        line = Line.from_json(next(r for r in rows if r[1] == 3)[4]["lines"]["d8h4"])
        self.assertEqual(line.score.win_pct(chess.BLACK), 100)  # mate: Black wins


if __name__ == "__main__":
    unittest.main()
