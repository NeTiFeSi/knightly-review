"""The review note (#138, phase 1): the whole game, the player's marks, the biggest mistake tagged, and the annotated
best line as its variation."""

import io
import unittest

import chess
import chess.pgn
from knightly import notes
from knightly.model import Game


def game(moves):
    return Game(
        source="lichess",
        id="g1",
        url="https://example.invalid/g1",
        white="w",
        black="b",
        user_is_white=True,
        end_ts=0,
        result="1-0",
        moves=moves,
    )


class ReviewPgnTest(unittest.TestCase):
    MOVES = ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6")

    def parse(self, text):
        return chess.pgn.read_game(io.StringIO(text))

    def test_the_note_is_marked_as_a_review_note(self):
        pgn = notes.review_pgn(game(list(self.MOVES)), [None] * 7, {}, first=2, best=[])
        self.assertEqual(self.parse(pgn).headers[notes.REVIEW_HEADER], "1")

    def test_the_whole_game_is_the_mainline(self):
        pgn = notes.review_pgn(game(list(self.MOVES)), [None] * 7, {}, first=2, best=["d2d4"])
        g = self.parse(pgn)
        self.assertEqual([m.uci() for m in g.mainline_moves()], list(self.MOVES))

    def test_the_biggest_mistake_is_tagged_and_marked(self):
        pgn = notes.review_pgn(game(list(self.MOVES)), [None] * 7, {2: 2}, first=2, best=["d2d4"])
        node = self.parse(pgn).mainline()
        nodes = list(node)
        mistake = nodes[2]
        self.assertIn("[%kr 1]", mistake.comment)
        self.assertEqual(mistake.nags, {2})
        self.assertEqual(sum("[%kr" in n.comment for n in nodes), 1)

    def test_the_annotated_best_line_is_a_variation_of_the_mistake(self):
        pgn = notes.review_pgn(game(list(self.MOVES)), [None] * 7, {}, first=2, best=["d2d4", "c7c5"])
        g = self.parse(pgn)
        parent = None
        for n in g.mainline():
            if n.move.uci() == "g1f3":
                break
            parent = n
        variants = [v.move.uci() for v in parent.variations]
        self.assertEqual(variants, ["g1f3", "d2d4"])
        alt = next(v for v in parent.variations if v.move.uci() == "d2d4")
        self.assertEqual([alt.move.uci()] + [m.uci() for m in alt.mainline_moves()], ["d2d4", "c7c5"])

    def test_the_best_line_carries_its_nag_so_the_card_accepts_it(self):
        pgn = notes.review_pgn(game(list(self.MOVES)), [None] * 7, {}, first=2, best=["d2d4"], best_nag=1)
        parent = list(self.parse(pgn).mainline())[1]
        alt = next(v for v in parent.variations if v.move.uci() == "d2d4")
        self.assertEqual(alt.nags, {1})

    def test_no_variation_when_the_best_move_is_the_played_one(self):
        pgn = notes.review_pgn(game(list(self.MOVES)), [None] * 7, {}, first=2, best=["g1f3"])
        parent = list(self.parse(pgn).mainline())[1]  # the position before the mistake
        self.assertEqual([v.move.uci() for v in parent.variations], ["g1f3"])


if __name__ == "__main__":
    unittest.main()
