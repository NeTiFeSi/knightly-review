import dataclasses
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import chess
import chess.pgn
from knightly import likeness, measure, moveinfo, summary
from knightly.history import History
from knightly.model import Game

MOVES = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"]
DAY = 86400


def game(id="now", end=10 * DAY, white="me", black="rival", result="1-0", **kw):
    kw.setdefault("start_ts", end - 300)
    return Game("lichess", id, "", white, black, white == "me", end, result, list(MOVES), "blitz", **kw)


class Maia:
    def policy(self, board, self_elo, oppo_elo):
        return [(m, 0.05) for m in board.legal_moves]


ANNOTATED = """1. e4 { [%eval 0.3] [%kr loss=0 p=0.6] } e5 { [%eval 0.3] [%kr loss=0 p=0.5] }
2. Qh5 { [%eval 0.0] [%kr loss=3 p=0.1] } Nc6 { [%eval 0.0] [%kr loss=0 p=0.6] }
3. Bc4 { [%eval 0.0] [%kr loss=0 p=0.5] } Nf6 $4 { [%eval #1] [%kr loss=48 p=0.01] } 4. Qxf7# { [%kr loss=0 p=0.9] } 1-0
"""


class Summary(unittest.TestCase):
    def setUp(self):
        self.pg = chess.pgn.read_game(io.StringIO(ANNOTATED))
        self.now = game(white_elo="1400", black_elo="1540")

    def test_the_book_ends_at_the_last_position_of_the_opening_table(self):
        for moves, plies in (
            ("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Kh1", 10),
            ("1. Nf3 Nc6 2. e4 e5", 4),
        ):
            self.assertEqual(summary.book_plies(chess.pgn.read_game(io.StringIO(moves))), plies, moves)

    def test_after_another_game(self):
        last = game("last", end=10 * DAY - 420, result="0-1", termination="outoftime", white_elo="1450")
        older = game("older", end=10 * DAY - 2000, result="0-1", termination="resign", white_elo="1500")
        lines = " | ".join(summary.before(self.pg, self.now, History([older, last, self.now])))
        self.assertIn("2 min after a loss by time.", lines)
        self.assertIn("Game 3 of this session", lines)
        self.assertIn("On a streak of 2 losses.", lines)
        self.assertIn("Opponent rated 140 above you.", lines)
        self.assertIn("Rematch of the game before: +0 =0 −2 so far.", lines)
        self.assertIn("100 below your peak", lines)
        self.assertIn("Opening: ", lines)
        self.assertIn("You had this opening position 2 times before, scoring 0%.", lines)

    def test_no_times_no_line_about_rest(self):
        last = game("last", end=9 * DAY, start_ts=0)
        now = game(start_ts=0)
        lines = summary.before(self.pg, now, History([last, now]))
        self.assertIn("The game before was a win by checkmate.", lines)
        self.assertFalse(any("session" in x or "break" in x for x in lines))

    def test_after(self):
        lines = " | ".join(summary.after(self.pg, self.now, History([]), Maia(), {True: 1400, False: 1540}))
        self.assertIn("Win by checkmate, 4 moves (1-0).", lines)
        self.assertIn("Turning point: 3... Nf6?? (−48%).", lines)
        self.assertIn("The opponent erred badly 1 time; you punished 1.", lines)
        self.assertNotIn("unlikely", lines)

    def test_clock(self):
        self.now.clocks = [180, 180, 170, 175, 100, 172, 98]
        self.now.clock_start = 180
        lines = " | ".join(summary.after(self.pg, self.now, History([]), Maia(), {True: 1400, False: 1540}))
        self.assertIn("you used 1:22 (left 1:38)", lines)
        self.assertIn("Your longest think: 1:10 on 3. Bc4. It was a good move.", lines)

    def test_accuracy(self):
        self.assertEqual(measure.accuracy([0, 0]), 100)
        self.assertLess(measure.accuracy([0, 0, 40]), 60)

    def test_elo_range_is_wide_when_every_rating_explains_the_moves(self):
        low, high = likeness.elo_range(list(self.pg.mainline()) * 2, Maia(), 1500)
        self.assertLessEqual(low, 1100)
        self.assertGreaterEqual(high, 2300)

    def test_the_ratings_played_like_are_read_back(self):
        with mock.patch.object(likeness, "elo_range", side_effect=[(1200, 1800), (1400, 2200)]):
            summary.add(self.pg, self.now, History([]), Maia(), {True: 1400, False: 1540})
        words = moveinfo.words(self.pg.end().comment)
        self.assertEqual(likeness.played_like(words), {"you": (1200, 1800), "opponent": (1400, 2200)})
        self.assertEqual(likeness.played_like("I think you like 1200–1800 games."), {})

    def test_the_ratings_played_like_on_the_scale_of_the_site(self):
        now = dataclasses.replace(self.now, source="chesscom", time_class="rapid")
        with mock.patch.object(likeness, "elo_range", side_effect=[(1200, 1800), (1400, 2200)]):
            summary.add(self.pg, now, History([]), Maia(), {True: 1400, False: 1540})
        comment = self.pg.end().comment
        self.assertIn("(Maia-3, Chess.com ratings): you like 700–1500, opponent like 1000–2000.", comment)
        self.assertEqual(likeness.played_like(comment), {"you": (1200, 1800), "opponent": (1400, 2200)})

    def test_suspicion(self):
        pg = chess.pgn.Game()
        node = pg
        for uci in ["g1f3", "g8f6", "f3g1", "f6g8"] * 11:
            node = node.add_variation(chess.Move.from_uci(uci))
            node.comment = "[%kr loss=0 p=0.03]"
        mine = [n for n in pg.mainline() if n.parent.turn()]
        text = summary.suspicion(mine, {n.ply(): 2.0 for n in mine})
        self.assertIn("22 of 22 moves strong and unlikely", text)
        self.assertIn("22 under 3 s, 22 of 22 within 1.5 s", text)
        self.assertEqual(summary.suspicion(mine[:10], {}), "")

    def test_the_comments_go_on_the_last_book_move_and_the_last_move(self):
        summary.add(self.pg, self.now, History([]), Maia(), {True: 1400, False: 1540}, lambda g: "Gone.")
        nodes = list(self.pg.mainline())
        self.assertIn("Before the game:", nodes[4].comment)
        self.assertIn("[%kr loss=0 p=0.5]", nodes[4].comment)
        self.assertIn("After the game:", nodes[-1].comment)
        self.assertIn("Gone.", nodes[-1].comment)


class Account(unittest.TestCase):
    def ask(self, source, status_code=200, body=None):
        response = mock.Mock(status_code=status_code, json=lambda: body)
        g = game()
        g.source = source
        with mock.patch("knightly.http.get", return_value=response):
            return summary.account_status(g, session=object())

    def test_answers(self):
        self.assertIn("terms of service", self.ask("lichess", body={"tosViolation": True}))
        self.assertIn("is active on Lichess", self.ask("lichess", body={}))
        self.assertIn("fair play", self.ask("chesscom", body={"status": "closed:fair_play_violations"}))
        self.assertIn("no longer exists on Chess.com", self.ask("chesscom", 404))
        self.assertEqual(self.ask("pgn"), "")


class EarlierAccuracy(unittest.TestCase):
    def test_moves_added_after_the_end_do_not_count(self):
        own = "1. e4 { [%kr loss=0] } e5 { After the game: Win by resignation, 2 moves (1-0). [%kr loss=0] }"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "game.pgn"
            path.write_text(own + " 2. Ba6 $4 { [%kr loss=60] } *")
            self.assertEqual(summary._file_accuracy(path, True), 100)


if __name__ == "__main__":
    unittest.main()
