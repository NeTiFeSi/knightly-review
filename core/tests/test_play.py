import io
import random
import tempfile
import unittest
from pathlib import Path

import chess
import chess.pgn
from knightly import database, pgnfiles, play, walk
from knightly.cache import SqliteCache
from knightly.options import Account, Options

SOURCE = """[White "Me"]
[Black "rival"]
[WhiteElo "1400"]
[BlackElo "1600"]
[Result "1-0"]

1. e4 e5 2. Bc4 (2. Qh5 Nc6 3. Bc4) 2... Nc6 3. Qh5 Nf6 1-0
"""
TO_MATE = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4"]


class Maia:
    def policy(self, board, self_elo, oppo_elo):
        self.asked = (self_elo, oppo_elo)
        return [(chess.Move.from_uci("g8f6"), 1.0)]


class Match(unittest.TestCase):
    def setUp(self):
        source = chess.pgn.read_game(io.StringIO(SOURCE))
        self.match = play.Match(source, "lichess", TO_MATE, chess.WHITE)
        self.opts = Options(accounts=[Account("lichess", "me")])

    def finish(self):
        maia = Maia()
        self.match.reply(maia, random.Random(1))
        self.assertEqual(maia.asked, (1600, 1400))
        self.match.move("h5f7")
        return self.match.game(self.opts, now=1000)

    def test_maia_waits_for_your_move(self):
        self.match.reply(Maia(), random.Random(1))
        before = self.match.board.fen()
        self.match.reply(Maia(), random.Random(1))
        self.assertEqual(self.match.board.fen(), before)

    def test_you_cannot_move_for_maia(self):
        with self.assertRaises(ValueError):
            self.match.move("g8f6")

    def test_mate(self):
        g = self.finish()
        self.assertEqual(self.match.said(), "Checkmate. You won.")
        self.assertEqual((g.white, g.black, g.result), ("me", "Maia-3 1600", "1-0"))
        self.assertEqual(g.moves, [*TO_MATE, "g8f6", "h5f7"])
        self.assertEqual(g.start_ply, 5)

    def test_resigning(self):
        self.match.resign()
        self.assertEqual(self.match.game(self.opts).result, "0-1")

    def test_an_unfinished_game_is_not_saved(self):
        with self.assertRaises(ValueError):
            self.match.game(self.opts)

    def test_it_is_one_of_your_games(self):
        g = self.finish()
        with tempfile.TemporaryDirectory() as tmp:
            cache = SqliteCache(Path(tmp) / "c.sqlite")
            cache.put_games([g])
            self.assertEqual([x.id for x in walk.my_games(self.opts, cache)], [g.id])
            cache.close()
        headers = pgnfiles.of_game(g).headers
        self.assertEqual(headers["KnightlyFrom"], "5")
        self.assertEqual(headers["Result"], "1-0")

    def timed(self):
        text = '[TimeControl "180+2"]\n' + SOURCE.replace("e4 e5", "e4 { [%clk 0:02:50] } e5 { [%clk 0:02:40] }")
        return play.Match(chess.pgn.read_game(io.StringIO(text)), "lichess", ["e2e4", "e7e5"], chess.WHITE)

    def test_the_clocks_go_on_from_the_position_with_time_to_settle_in(self):
        m = self.timed()
        self.assertEqual(m.left, {chess.WHITE: 180.0, chess.BLACK: 160.0})
        m.start_clock(100)
        self.assertEqual(m.remaining(chess.WHITE, 130), 150)
        m.move("g1f3", now=130)
        self.assertEqual(m.left[chess.WHITE], 152)
        self.assertEqual(m.clocks, [170, 160, 152])

    def test_running_out_of_time_loses(self):
        m = self.timed()
        m.start_clock(0)
        self.assertTrue(m.tick(500))
        self.assertEqual(m.said(), "You ran out of time.")
        self.assertEqual(m.game(self.opts).termination, "outoftime")

    def test_no_time_control_no_clock(self):
        self.assertIsNone(self.match.remaining(chess.WHITE, 5))
        self.assertFalse(self.match.tick(1e9))

    def test_the_explorer_counts_only_what_was_played(self):
        g = self.finish()
        index = database.Index()
        moves = [chess.Move.from_uci(m) for m in g.moves]
        index.add("k", database.Entry("a", "b", "", 1.0), chess.Board(), moves, g.start_ply)
        self.assertEqual(index.at(chess.Board())["games"], 0)
        self.assertEqual(index.at(self.match.board)["games"], 1)


if __name__ == "__main__":
    unittest.main()
