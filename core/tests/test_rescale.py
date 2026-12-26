"""Old comments, with Lichess's ratings, on the scale of Chess.com."""

import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from knightly import http, likeness, rescale

HEAD = """[Event "Rated rapid game"]
[Site "https://www.chess.com/game/live/1"]
[Date "2026.06.07"]
[Round "?"]
[White "a"]
[Black "b"]
[Result "1-0"]
[WhiteElo "1212"]
[BlackElo "1133"]
[TimeControl "1800+0"]

"""
# As version 0.4 wrote it: 1212 and 1133 are 1585 and 1527 on Lichess.
OLD = HEAD + (
    "1. f3 $2 { Loses 12%. Best was e4. This mistake is expected from a player rated 1585 (Maia-3: 24% for it, 17% for"
    " e4). Finding a good move here is only expected from about 2000. [%eval -1.0,10] [%kr loss=12 maia=2 p=0.24 why=1] }"
    " ( 1. e4 $5 { Costs nothing, and 51% of replies at 1527 are mistakes. } 1... e5 { Played by 21% at 1527. } )"
    " 1... e5 $3 { The only move. Played by 5% of players rated 1527. My 1585 idea at 1527. } 2. g3 { After the game: Win,"
    " 2 moves (1-0). \u2022 Played (Maia-3, Lichess ratings): you like 1200\u20131800, opponent like 1400\u20132200."
    " \u2022 Opponent rated 79 below you. } 1-0\n"
)


class Text(unittest.TestCase):
    def setUp(self):
        self.new = rescale.text(OLD, "chesscom")

    def test_the_ratings_of_the_player_each_sentence_is_about(self):
        for said in (
            "expected from a player rated 1212 (",
            "51% of replies at 1133 are mistakes",
            "Played by 21% at 1133.",
            "Played by 5% of players rated 1133.",
            "Opponent rated 79 below you.",
        ):
            self.assertIn(said, self.new)

    def test_from_which_rating_a_good_move_is_expected(self):
        self.assertIn("only expected from about 1800.", self.new)
        self.assertIn("gap=415]", self.new)  # 2000 - 1585: the order of new cards stays

    def test_the_ratings_played_like(self):
        self.assertIn("(Maia-3, Chess.com ratings): you like 700\u20131500, opponent like 1000\u20132000.", self.new)
        self.assertEqual(likeness.played_like(self.new), likeness.played_like(OLD))
        self.assertEqual(likeness.played_like(OLD), {"you": (1200, 1800), "opponent": (1400, 2200)})

    def test_nothing_else_changes(self):
        def rest(text):
            text = re.sub(r"\(Maia-3, \S+ ratings\):[^.]*| gap=\d+| \[%like[^]]*\]", "", text)
            return re.sub(r"((?:rated|% at|replies at|about)) \d{4}", r"\1", text)

        self.assertEqual(rest(self.new), rest(OLD))
        self.assertIn("My 1585 idea at 1527.", self.new)

    def test_once_is_enough(self):
        self.assertIsNone(rescale.text(self.new, "chesscom"))

    def test_a_new_file_in_which_one_rating_is_the_others_on_lichess(self):
        head = HEAD.replace("1133", "1585")  # 1212 on Lichess is 1585
        self.assertIsNone(rescale.text(head + "1. e4 e5 { Played by 21% at 1585. } 1-0\n", "chesscom"))

    def test_other_sites_and_games_that_cannot_be_read_stay(self):
        self.assertIsNone(rescale.text(OLD, "lichess"))
        with self.assertLogs("chess.pgn", "ERROR"):
            self.assertIsNone(rescale.text(OLD.replace("2. g3", "2. Qh7"), "chesscom"))

    def test_a_sentence_the_player_changed_is_theirs(self):
        for mine in ("about 1200-1800, I think", "you like 1200–1800, says Maia"):
            new = rescale.text(OLD.replace("you like 1200–1800, opponent like 1400–2200", mine), "chesscom")
            self.assertIn(f"Played (Maia-3, Lichess ratings): {mine}.", new)
            self.assertNotIn("[%like", new)
            self.assertIn("a player rated 1212", new)

    def test_a_file_with_more_than_the_game_stays(self):
        for more in ('\n[Event "Mine"]\n\n1. d4 { my own analysis } *\n', "\n; my notes\n"):
            self.assertIsNone(rescale.text(OLD + more, "chesscom"))


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("a [chesscom-1]", "b [chesscom-2]", "c [lichess-1]"):
            (self.dir / f"{name}.pgn").write_text(OLD, encoding="utf-8")

    def convert(self):
        changed, done = rescale.folder(self.dir, threading.Event())
        return [p.name[0] for p in changed], done

    def test_the_files_of_chess_com(self):
        self.assertEqual(self.convert(), (["a", "b"], True))
        self.assertEqual((self.dir / "c [lichess-1].pgn").read_text(encoding="utf-8"), OLD)
        self.assertEqual(self.convert(), ([], True))
        self.assertEqual(len(os.listdir(self.dir)), 3)

    def test_a_file_in_use_is_left_for_the_next_time(self):
        replace = os.replace

        def busy(tmp, path):
            if path.name.startswith("a"):
                raise PermissionError("in use")
            replace(tmp, path)

        with mock.patch.object(rescale.pgnfiles.os, "replace", busy), self.assertLogs("knightly.rescale", "ERROR"):
            self.assertEqual(self.convert(), (["b"], False))
        self.assertEqual(len(os.listdir(self.dir)), 3)
        self.assertEqual(self.convert(), (["a"], True))

    def test_a_file_saved_meanwhile_is_not_overwritten(self):
        text = rescale.text

        def edited(pgn, source):
            (self.dir / "a [chesscom-1].pgn").write_text(OLD + " ", encoding="utf-8")
            return text(pgn, source)

        with mock.patch.object(rescale, "text", edited):
            self.assertEqual(self.convert(), (["b"], False))

    def test_a_file_that_can_never_be_read_does_not_keep_it_from_ending(self):
        (self.dir / "a [chesscom-1].pgn").write_bytes(b"\xff\xfe")
        with self.assertLogs("knightly.rescale", "ERROR"):
            self.assertEqual(self.convert(), (["b"], True))

    def test_a_folder_that_is_not_there(self):
        self.dir = self.dir / "gone"
        self.assertEqual(self.convert(), ([], False))

    def test_it_can_be_stopped(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(http.Cancelled):
            rescale.folder(self.dir, cancel)


if __name__ == "__main__":
    unittest.main()
