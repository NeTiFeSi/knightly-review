"""The benchmark of purpose metrics (#91): its fixtures, how it reads notes, and a run with no engine."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

import chess
import chess.pgn
from helpers import FIXTURES, SCHOLAR_MOVES, FakeAnalyser
from knightly import bench
from knightly.sources.pgn import parse_game
from test_core import PUNISH_TABLE

# This branch waits for `min_games` annotated games before any candidate; the tests have two.
CONFIGURE = lambda cfg: bench.override(cfg, {"small_base": "mine"})
ALLOWED = ["Event", "Site", "Date", "Round", "White", "Black", "Result", "WhiteElo", "BlackElo", "TimeControl"]


class FixturesTest(unittest.TestCase):
    """The committed fixtures stay anonymous and readable by the PGN source."""

    def setUp(self):
        self.players = bench.fixtures()

    def test_eight_players_of_thirty_games(self):
        self.assertEqual(len(self.players), 8)
        for label, games in self.players.items():
            self.assertRegex(label, r"^bench-\d+$")
            self.assertEqual(len(games), 30, label)

    def test_only_the_allowed_headers_and_no_names(self):
        for label, games in self.players.items():
            for g in games:
                self.assertEqual(list(g.headers), ALLOWED, label)
                self.assertEqual(g.headers["Site"], "?")
                self.assertEqual({g.headers["White"], g.headers["Black"]}, {label, "opponent"})
                for node in g.mainline():
                    self.assertRegex(node.comment, r"^(\[%clk [0-9:.]+\])?$")

    def test_one_date_per_game_oldest_first(self):
        for label, games in self.players.items():
            dates = [g.headers["Date"] for g in games]
            self.assertEqual(dates, sorted(set(dates)), label)

    def test_the_pgn_source_reads_every_game_as_rated_with_clocks(self):
        for label, games in self.players.items():
            for g in games:
                game = parse_game(g)
                self.assertIsNotNone(game, label)
                self.assertTrue(game.rated, label)
                self.assertIn(game.time_class, ("blitz", "rapid"), label)
                self.assertTrue(game.clocks, label)


class NoteShapeTest(unittest.TestCase):
    def test_a_mistake_note_and_a_tree_note(self):
        self.assertEqual(bench.note_shape((FIXTURES / "generated_note.pgn").read_text())[1], "mistake")
        self.assertEqual(bench.note_shape((FIXTURES / "generated_sub_note.pgn").read_text())[1], "tree")

    def test_the_date_of_the_game(self):
        date, _kind = bench.note_shape((FIXTURES / "generated_note.pgn").read_text())
        self.assertEqual(date, "2026.10.26")


def _game(moves: list[str], date: str, black: str, result: str) -> chess.pgn.Game:
    board, g = chess.Board(), chess.pgn.Game()
    g.headers.update(
        {
            "Event": "Rated blitz game",
            "Site": "?",
            "Date": date,
            "White": "opponent",
            "Black": black,
            "Result": result,
            "TimeControl": "300+0",
        }
    )
    node = g
    for i, uci in enumerate(moves):
        move = chess.Move.from_uci(uci)
        node = node.add_variation(move)
        node.comment = f"[%clk 0:04:{59 - i:02d}]"
        board.push(move)
    return g


class OverrideTest(unittest.TestCase):
    def test_flat_names_typed_like_the_default(self):
        cfg = bench.Config()
        bench.override(cfg, {"sf_depth": "16", "include_opponent": "true", "min_loss": "2.5"})
        self.assertEqual(cfg.annotate.sf_depth, 16)
        self.assertIs(cfg.select.include_opponent, True)
        self.assertEqual(cfg.select.min_loss, 2.5)

    def test_an_unknown_name(self):
        with self.assertRaises(KeyError):
            bench.override(bench.Config(), {"no_such_setting": "1"})


class RunTest(unittest.TestCase):
    """Both runs, with scripted evals (the scholar's mate, a mistake of the player's with Black)."""

    def test_a_mistake_in_the_newest_game_is_timed_as_the_last_game(self):
        label = "bench-1"
        games = [
            _game(["d2d4", "d7d5", "c2c4", "e7e6"], "2000.01.01", label, "1/2-1/2"),
            _game(SCHOLAR_MOVES, "2000.01.02", label, "1-0"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            res = bench.run_player(
                label,
                games,
                Path(tmp),
                "stockfish",
                configure=CONFIGURE,
                analyser_factory=lambda *a: FakeAnalyser(table=PUNISH_TABLE),
            )
            self.assertEqual(res.games, 2)
            self.assertIsNone(res.ttfc_cold)  # the older game has no mistake
            self.assertIsNotNone(res.ttfc_last)
            self.assertTrue(res.cold_finished)
            self.assertEqual({e.run for e in res.events}, {"last"})
            self.assertEqual({e.date for e in res.events if e.kind == "mistake"}, {"2000.01.02"})
            self.assertEqual(res.mistakes, 1)
            self.assertEqual(res.notes, res.mistakes + res.tree_notes)
            self.assertEqual(res.cards, sum(e.new_cards for e in res.events))
            self.assertGreater(res.cards, 0)
            self.assertEqual(res.games_with_notes, 1)

            meta = {"date": "2000-01-04", "revision": "abc", "machine": {"cpu": "x", "threads": 1, "stockfish": "sf"}}
            json_path, md_path = bench.write_report([res], meta, Path(tmp) / "out")
            self.assertTrue(json_path.exists())
            md = md_path.read_text()
            self.assertIn("| bench-1 | 2 | — |", md)
            self.assertIsNone(re.search(r"opponent", md))

    def test_the_tree_limit_cuts_a_tree_and_keeps_the_mistake_note(self):
        label = "bench-1"
        games = [
            _game(["d2d4", "d7d5", "c2c4", "e7e6"], "2000.01.01", label, "1/2-1/2"),
            _game(SCHOLAR_MOVES, "2000.01.02", label, "1-0"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            res = bench.run_player(
                label,
                games,
                Path(tmp),
                "stockfish",
                configure=CONFIGURE,
                analyser_factory=lambda *a: FakeAnalyser(table=PUNISH_TABLE),
                tree_minutes=1e-9,  # every tree is cut at its first search
            )
            self.assertGreaterEqual(res.trees_cut, 1)
            self.assertEqual(res.mistakes, 1)
        from knightly.follow import Tree
        from knightly.stages import build, manage

        self.assertIs(build.Tree, Tree)  # put back after the run
        self.assertIs(manage.Tree, Tree)

    def test_a_newest_game_without_a_puzzle_has_no_last_game_time(self):
        label = "bench-1"
        games = [
            _game(SCHOLAR_MOVES, "2000.01.01", label, "1-0"),
            _game(["d2d4", "d7d5", "c2c4", "e7e6"], "2000.01.02", label, "1/2-1/2"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            res = bench.run_player(
                label,
                games,
                Path(tmp),
                "stockfish",
                configure=CONFIGURE,
                analyser_factory=lambda *a: FakeAnalyser(table=PUNISH_TABLE),
            )
        self.assertIsNotNone(res.ttfc_cold)
        self.assertIsNone(res.ttfc_last)


if __name__ == "__main__":
    unittest.main()
