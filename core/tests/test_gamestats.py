"""Your play in one game (accuracy, ACPL, a rough Elo) and the rules that leave a game without puzzles."""

from __future__ import annotations

import unittest

import chess
from helpers import S, game_from
from knightly import gamestats
from knightly.cache import fen_key
from knightly.config import Config
from knightly.engine import stopping
from knightly.model import Line

# The knights go out and back: a long game whose every position has a choice. You play White.
SHUFFLE = ["g1f3", "g8f6", "f3g1", "f6g8"] * 12
EVEN = S(0, 300, 400, 300)  # 50 %
WORSE = S(-100, 250, 400, 350)  # 45 % for White: a move that drops to it loses 5 points and 100 centipawns
WON = S(900, 950, 50, 0)  # 97.5 %: decided


def annotations(moves: list[str], best=EVEN, played=EVEN, plies=None) -> dict:
    """The annotations of White's moves: each position's best line and the played move's line."""
    have = {}
    board = chess.Board()
    for ply, move in enumerate(moves):
        if ply % 2 == 0 and (plies is None or ply in plies):
            data = {
                "criterion": stopping.VERSION,
                "best": Line(best, ["b1c3"]).to_json(),
                "lines": {move: Line(played, [move]).to_json()},
            }
            have[(fen_key(board.fen()), ply, 1)] = (20, data)
        board.push_uci(move)
    return have


def game(result="1-0", moves=SHUFFLE):
    return game_from(moves, white=True, id="g", result=result)


class PlayTest(unittest.TestCase):
    def test_lichess_move_accuracy(self):
        self.assertAlmostEqual(gamestats.move_accuracy(0), 100, places=0)
        self.assertAlmostEqual(gamestats.move_accuracy(10), 64, places=0)
        self.assertAlmostEqual(gamestats.move_accuracy(20), 40, places=0)

    def test_perfect_play(self):
        p = gamestats.play(game(), annotations(SHUFFLE))
        self.assertEqual(p.moves, 16)  # White's moves from ply 16 on
        self.assertAlmostEqual(p.accuracy, 100, places=0)
        self.assertEqual(p.acpl, 0)
        self.assertEqual(p.elo, 3100)

    def test_a_loss_on_every_move(self):
        p = gamestats.play(game(), annotations(SHUFFLE, played=WORSE))
        self.assertAlmostEqual(p.accuracy, gamestats.move_accuracy(5), places=3)
        self.assertEqual(p.acpl, 100)
        self.assertAlmostEqual(p.elo, 3100 * 0.36788, places=0)

    def test_decided_positions_and_the_opening_do_not_count(self):
        self.assertEqual(gamestats.play(game(), annotations(SHUFFLE, best=WON, played=WON)).moves, 0)
        self.assertEqual(gamestats.play(game(), annotations(SHUFFLE, plies=range(16))).moves, 0)

    def test_too_few_moves_tell_nothing(self):
        p = gamestats.play(game(), annotations(SHUFFLE, plies=range(16, 32)))
        self.assertEqual((p.moves, p.accuracy, p.acpl, p.elo), (8, None, None, None))


class SkipTest(unittest.TestCase):
    def sel(self, **kw):
        return Config.from_dict(kw).select

    def test_no_rules_no_skipping(self):
        self.assertFalse(gamestats.skips(game(), annotations(SHUFFLE), self.sel()))

    def test_each_rule(self):
        have = annotations(SHUFFLE)  # perfect play: accuracy 100, ACPL 0, Elo 3100
        self.assertTrue(gamestats.skips(game("1-0"), {}, self.sel(skip_rules=["won"])))
        self.assertFalse(gamestats.skips(game("0-1"), {}, self.sel(skip_rules=["won"])))
        self.assertTrue(gamestats.skips(game(), have, self.sel(skip_rules=["accuracy"])))
        self.assertTrue(gamestats.skips(game(), have, self.sel(skip_rules=["elo"])))
        self.assertTrue(gamestats.skips(game(), have, self.sel(skip_rules=["acpl"])))
        worse = annotations(SHUFFLE, played=WORSE)  # accuracy 72, ACPL 100, Elo 1140
        for rule in ("accuracy", "elo", "acpl"):
            self.assertFalse(gamestats.skips(game(), worse, self.sel(skip_rules=[rule])), rule)
        self.assertTrue(gamestats.skips(game(), worse, self.sel(skip_rules=["elo"], skip_elo_above=1000)))

    def test_an_unknown_metric_never_skips(self):
        self.assertFalse(gamestats.skips(game(), {}, self.sel(skip_rules=["accuracy", "elo", "acpl"])))

    def test_any_or_all(self):
        lost = game("0-1")
        have = annotations(SHUFFLE)  # ACPL 0
        rules = ["won", "acpl"]
        self.assertTrue(gamestats.skips(lost, have, self.sel(skip_rules=rules, skip_logic="any")))
        self.assertFalse(gamestats.skips(lost, have, self.sel(skip_rules=rules, skip_logic="all")))
        self.assertTrue(gamestats.skips(game("1-0"), have, self.sel(skip_rules=rules, skip_logic="all")))


if __name__ == "__main__":
    unittest.main()
