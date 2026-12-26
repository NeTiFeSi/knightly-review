import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import chess
import chess.pgn
from knightly import database, pgnfiles
from knightly.cache import SqliteCache
from knightly.model import Game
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
        self.folder = folder
        self.opts = Options(accounts=[Account("pgn", "me")], pgn_dir=str(folder))
        self.index = database.build(self.opts, None)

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

    def test_what_was_added_after_the_end_of_a_game(self):
        text = '[White "me"]\n[Black "e"]\n[Result "1-0"]\n\n1. h4 h5 { [%end] } 2. h3 1-0\n'
        (self.folder / "game [pgn-9].pgn").write_text(text)
        index = database.build(self.opts, None)
        board = chess.Board()
        board.push_san("h4")
        self.assertEqual(index.at(board)["games"], 1)
        board.push_san("h5")
        self.assertEqual(index.at(board)["moves"], [])

    def test_an_update_reads_only_the_files_that_changed(self):
        (self.folder / "new [pgn-9].pgn").write_text('[White "me"]\n[Black "e"]\n\n1. c4 *\n')
        with mock.patch.object(pgnfiles, "read_mainline", wraps=pgnfiles.read_mainline) as read:
            database.update(self.index, self.opts, None)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(self.index.at(chess.Board())["games"], 5)

    def test_an_update_follows_deleted_and_edited_files(self):
        (self.folder / "game [pgn-0].pgn").unlink()
        (self.folder / "game [pgn-3].pgn").write_text('[White "me"]\n[Black "d"]\n[Result "1-0"]\n\n1. e4 e5 1-0\n')
        database.update(self.index, self.opts, None)
        out = self.index.at(chess.Board())
        self.assertEqual((out["games"], len(out["list"])), (3, 3))
        e4 = next(m for m in out["moves"] if m["san"] == "e4")
        self.assertEqual((e4["games"], e4["win"], e4["loss"]), (2, 1, 1))
        self.assertNotIn("Nf3", {m["san"] for m in out["moves"]})

    def test_a_result_only_after_the_moves(self):
        for head in ("", '[Result "*"]\n'):
            text = f'[White "me"]\n{head}\n1. e4 e5 1-0\n'
            self.assertEqual(pgnfiles.read_mainline(text).headers["Result"], "1-0")

    def test_the_mainline_is_read_as_the_tree_would_give_it(self):
        text = (
            '[FEN "4k3/8/8/8/8/8/4P3/4K3 b - - 0 7"]\n[SetUp "1"]\n\n'
            "7... Kd7 $4 ( 7... Ke7 $1 8. e4 $2 ) 8. e3?! { a comment } Kc6 *\n"
        )
        found = pgnfiles.read_mainline(text)
        tree = chess.pgn.read_game(io.StringIO(text))
        self.assertEqual(found.moves, list(tree.mainline_moves()))
        self.assertEqual(found.nags, [n.nags for n in tree.mainline()])
        self.assertEqual(found.headers.board(), tree.board())

    def test_an_update_drops_downloaded_games_older_than_the_look_back(self):
        now = int(time.time())
        path = self.folder / "cache.sqlite"
        cache = SqliteCache(path)
        self.addCleanup(cache.close)
        games = [
            Game("lichess", str(age), "", "me", "x", True, now - age * 86400, "1-0", ["a2a4"], time_class="rapid")
            for age in (1, 25)
        ]
        cache.put_games(games, "me")
        self.opts.accounts.append(Account("lichess", "me"))
        self.opts.history_days, self.opts.time_classes = 30, []
        database.update(self.index, self.opts, path)
        self.assertEqual(self.index.at(chess.Board())["games"], 6)
        with mock.patch("time.time", return_value=now + 10 * 86400):
            database.update(self.index, self.opts, path)
        self.assertEqual(self.index.at(chess.Board())["games"], 5)  # the files stay, whatever their age

    def test_a_file_with_a_bad_position_is_skipped(self):
        for i, head in enumerate(('[FEN "garbage"]\n[SetUp "1"]', '[Variant "Unknown"]')):
            (self.folder / f"a [pgn-bad{i}].pgn").write_text(f'[White "me"]\n{head}\n\n1. e4 *\n')
        (self.folder / "z [pgn-9].pgn").write_text('[White "me"]\n\n1. e4 *\n')
        with self.assertLogs(database.log, "ERROR") as logs:
            database.update(self.index, self.opts, None)
        self.assertEqual((len(logs.records), self.index.at(chess.Board())["games"]), (2, 5))


if __name__ == "__main__":
    unittest.main()
