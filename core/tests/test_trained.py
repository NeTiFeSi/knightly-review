import unittest

import chess
from knightly import trained
from knightly.cache import fen_key
from knightly.model import Game

# 1. e4 e5 2. Nf3 — the user plays White; after 1. e4 e5 White is to move in this position.
MOVES = ["e2e4", "e7e5", "g1f3", "b8c6"]
AFTER_E5 = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"


def game(moves=MOVES, user_is_white=True, end_ts=2000):
    return Game(
        source="lichess",
        id="g1",
        url="",
        white="me" if user_is_white else "them",
        black="them" if user_is_white else "me",
        user_is_white=user_is_white,
        end_ts=end_ts,
        result="*",
        moves=list(moves),
    )


def card(answer="g1f3", mistake="f1c4", reviewed_at=1000.0, fen=AFTER_E5, key="puzzle:1:abc"):
    return trained.Card(key=key, fen_key=fen_key(fen), answer=answer, mistake=mistake, reviewed_at=reviewed_at)


class FindTest(unittest.TestCase):
    def test_found_when_the_user_plays_the_answer(self):
        got = trained.find(game(), [card()])
        self.assertEqual(got, [trained.Event(trained.FOUND, "puzzle:1:abc", 2, "g1f3")])

    def test_repeated_mistake(self):
        got = trained.find(game(moves=["e2e4", "e7e5", "f1c4", "b8c6"]), [card()])
        self.assertEqual(got, [trained.Event(trained.REPEATED, "puzzle:1:abc", 2, "f1c4")])

    def test_other_moves_are_not_reported(self):
        self.assertEqual(trained.find(game(moves=["e2e4", "e7e5", "d2d4"]), [card()]), [])

    def test_the_opponents_move_is_never_credited(self):
        # White, the opponent, is to move in the card's position: nothing is credited to the user.
        g = game(moves=["e2e4", "e7e5", "g1f3"], user_is_white=False)
        self.assertEqual(trained.find(g, [card(fen=AFTER_E5)]), [])

    def test_black_user_finds_a_black_card(self):
        board = chess.Board()
        board.push_uci("e2e4")  # Black is to move here
        g = game(moves=["e2e4", "e7e5", "g1f3"], user_is_white=False)
        c = card(answer="e7e5", mistake="c7c5", fen=board.fen())
        self.assertEqual(trained.find(g, [c]), [trained.Event(trained.FOUND, "puzzle:1:abc", 1, "e7e5")])

    def test_transposition_matches_by_position_not_move_number(self):
        other = AFTER_E5.replace(" 0 2", " 4 9")
        self.assertEqual(len(trained.find(game(), [card(fen=other)])), 1)

    def test_never_reviewed_is_not_credited(self):
        self.assertEqual(trained.find(game(), [card(reviewed_at=None)]), [])

    def test_reviewed_only_after_the_game_is_not_credited(self):
        self.assertEqual(trained.find(game(end_ts=900), [card(reviewed_at=1000.0)]), [])

    def test_two_cards_on_one_position_with_different_answers(self):
        a = card(key="puzzle:1:aaa", answer="g1f3", mistake="f1c4")
        b = card(key="puzzle:2:bbb", answer="d2d4", mistake="b1c3")
        self.assertEqual(
            [(e.kind, e.key) for e in trained.find(game(moves=["e2e4", "e7e5", "d2d4"]), [a, b])],
            [(trained.FOUND, "puzzle:2:bbb")],
        )
        self.assertEqual(
            [(e.kind, e.key) for e in trained.find(game(moves=["e2e4", "e7e5", "f1c4"]), [a, b])],
            [(trained.REPEATED, "puzzle:1:aaa")],
        )

    def test_illegal_move_stops_the_scan_and_keeps_earlier_events(self):
        got = trained.find(game(moves=["e2e4", "e7e5", "g1f3", "e2e4", "g1f3"]), [card()])
        self.assertEqual([e.kind for e in got], [trained.FOUND])
        self.assertEqual(trained.find(game(moves=["e2e4", "e2e4", "g1f3"]), [card()]), [])

    def test_no_cards(self):
        self.assertEqual(trained.find(game(), []), [])


PUZZLE_PGN = """[Event "?"]

1. e4 e5 2. Bc4 {[%kr 1]} (2. Nf3 {[%kr 1]}) 2... Nc6 *
"""


class CardsOfNoteTest(unittest.TestCase):
    def test_reads_the_mistake_and_the_tagged_answer(self):
        got = trained.cards_of_note("puzzle:1:abc", PUZZLE_PGN, {1: 1000.0})
        self.assertEqual(got, [trained.Card("puzzle:1:abc", fen_key(AFTER_E5), "g1f3", "f1c4", 1000.0)])

    def test_the_card_is_found_by_the_find_of_the_same_position(self):
        (c,) = trained.cards_of_note("puzzle:1:abc", PUZZLE_PGN, {1: 1000.0})
        self.assertEqual(trained.find(game(), [c]), [trained.Event(trained.FOUND, "puzzle:1:abc", 2, "g1f3")])

    def test_only_the_reviewed_position_is_trained(self):
        pgn = PUZZLE_PGN.replace(" *\n", " 3. Qh5 {[%kr 2]} (3. Bb5 {[%kr 2]}) *\n")
        got = trained.cards_of_note("puzzle:1:abc", pgn, {1: 1000.0})
        self.assertEqual([c.reviewed_at for c in got], [1000.0, None])

    def test_no_answer_no_card(self):
        self.assertEqual(trained.cards_of_note("puzzle:1:abc", '[Event "?"]\n\n1. e4 e5 2. Bc4 {[%kr 1]} *\n', {}), [])


class CheckTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        from knightly.cache import SqliteCache

        self.dir = tempfile.TemporaryDirectory()
        self.cache = SqliteCache(Path(self.dir.name) / "c.sqlite")

    def tearDown(self):
        self.cache.close()
        self.dir.cleanup()

    def test_each_game_is_new_once_and_an_older_game_from_another_source_is_still_checked(self):
        g = game(end_ts=5000)
        self.cache.put_games([g], "me")
        self.assertEqual(trained.new_games(self.cache), [])  # the first time: the cache's games are history
        self.assertEqual(trained.new_games(self.cache), [])
        new = Game(**{**g.__dict__, "source": "pgn", "id": "new", "end_ts": 6000})
        self.cache.put_games([new], "")
        self.assertEqual([x.id for x in trained.new_games(self.cache)], ["new"])
        trained.mark_checked(self.cache, [new])
        self.assertEqual(trained.new_games(self.cache), [])

    def test_events_are_logged_and_dated_on_the_card(self):
        g = game(end_ts=1_700_000_000)
        ev = [trained.Event(trained.FOUND, "puzzle:1:abc", 2, "g1f3")]
        trained.record(self.cache, [(g, ev)])
        self.assertEqual(self.cache.get(trained.LOG_KEY), [[1_700_000_000, "puzzle:1:abc", "found"]])
        self.assertTrue(trained.line(1_700_000_000, trained.REPEATED).startswith("Came up again on "))
        self.assertIn("you found it.", trained.line(1_700_000_000, trained.FOUND))

    def test_nothing_is_marked_until_mark_checked(self):
        trained.new_games(self.cache)  # sets the history mark (empty)
        self.cache.put_games([game(end_ts=5000)], "me")
        self.assertEqual(len(trained.new_games(self.cache)), 1)
        self.assertEqual(len(trained.new_games(self.cache)), 1)

    def test_a_variation_is_not_a_card_and_another_cards_answer_is_not_taken(self):
        self.assertEqual(
            trained.cards_of_note("puzzle:1:abc", '[Event "?"]\n\n1. e4 {[%kr 1]} (1. d4 {[%kr 2]}) *\n', {}), []
        )


if __name__ == "__main__":
    unittest.main()
