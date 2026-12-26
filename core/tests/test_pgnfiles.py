import io
import tempfile
import unittest
from pathlib import Path

import chess
import chess.pgn
from knightly import pgnfiles
from knightly.model import Game


def game(**kw):
    base = {
        "source": "lichess",
        "id": "abcd1234",
        "url": "https://lichess.org/abcd1234",
        "white": "me",
        "black": "you",
        "user_is_white": True,
        "end_ts": 1_700_000_000,
        "result": "1-0",
        "moves": ["e2e4", "e7e5"],
        "clocks": [180.0, 179.0],
    }
    return Game(**{**base, **kw})


class End(unittest.TestCase):
    """Moves added after a game's last one follow it in the file."""

    def played(self, moves):
        text = f"{moves} *"
        read = pgnfiles.read_mainline(text)
        line = pgnfiles.played(chess.pgn.read_game(io.StringIO(text)))
        self.assertEqual(read.moves, [n.move for n in line])
        self.assertEqual((len(read.nags), len(read.comments)), (len(line), len(line)))
        return len(line)

    def test_at_the_summary(self):
        self.assertEqual(
            self.played(
                "1. e4 e5 { Fine. After the game: Win by resignation, 2 moves (1-0). [%kr loss=0] } 2. Nf3 $4 Nc6"
            ),
            2,
        )

    def test_at_a_summary_that_another_program_wrapped(self):
        self.assertEqual(self.played("1. e4 e5 { After\nthe game: Draw, 2\nmoves (1/2-1/2). } 2. Nf3"), 2)

    def test_not_where_the_player_writes_the_same_words(self):
        self.assertEqual(self.played("1. e4 { After the game: the engine prefers d4 } e5 2. Nf3 Nc6"), 4)

    def test_at_our_note_before_all_else(self):
        self.assertEqual(
            self.played("1. e4 { [%end] } e5 { After the game: Win by resignation, 2 moves (1-0). } 2. Nf3"), 1
        )

    def test_all_count_when_nothing_tells(self):
        self.assertEqual(self.played("1. e4 e5 2. Nf3"), 3)
        self.assertEqual(self.played("1. e4 { [%clk 0:03:00] } e5 { [%clk 0:03:00] } 2. Nf3"), 3)
        self.assertEqual(self.played(""), 0)

    def test_what_turned_out_to_hold_after_it_is_left_out(self):
        text = "1. e4 { [%held 20] } e5 { [%end] } 2. Nf3 { [%held 20] } *"
        self.assertEqual(pgnfiles.read_mainline(text).held, {0})


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_round_trip(self):
        g = game()
        path = pgnfiles.write(self.dir, g, pgnfiles.of_game(g))
        read = chess.pgn.read_game(io.StringIO(path.read_text()))
        self.assertEqual(read.errors, [])
        self.assertEqual([m.uci() for m in read.mainline_moves()], g.moves)
        self.assertEqual(read.next().clock(), 180)

    def test_an_existing_file_is_never_written_again(self):
        g = game()
        path = pgnfiles.write(self.dir, g, pgnfiles.of_game(g))
        path.write_text("my edits")
        self.assertIsNone(pgnfiles.write(self.dir, g, pgnfiles.of_game(g)))
        self.assertEqual(path.read_text(), "my edits")

    def test_found_by_game_whatever_the_rest_of_the_name(self):
        (self.dir / "renamed by me [lichess-abcd1234].pgn").write_text("x")
        self.assertIsNone(pgnfiles.write(self.dir, game(), pgnfiles.of_game(game())))

    def test_names_are_safe(self):
        self.assertNotIn("/", pgnfiles.name(game(white="../../etc", black="a/b")))

    def test_lichess_ratings_as_they_are(self):
        self.assertEqual(
            pgnfiles.maia_ratings(game(white_elo="1600", black_elo="1720")), {chess.WHITE: 1600, chess.BLACK: 1720}
        )

    def test_chesscom_ratings_on_lichess_scale(self):
        r = pgnfiles.maia_ratings(game(source="chesscom", white_elo="500", black_elo="500", time_class="blitz"))
        self.assertGreater(r[chess.WHITE], 900)

    def test_missing_ratings(self):
        self.assertEqual(pgnfiles.maia_ratings(game()), {chess.WHITE: 1500, chess.BLACK: 1500})
        self.assertEqual(pgnfiles.maia_ratings(game(white_elo="1300"))[chess.BLACK], 1300)


if __name__ == "__main__":
    unittest.main()
