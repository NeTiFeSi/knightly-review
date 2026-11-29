"""The study stage: guess-the-move cards from another player's games, at positions you also reach."""

from __future__ import annotations

import io
import time
import unittest

import chess.pgn
from helpers import FakeAnalyser, S, board_at, game_from, scholar_game
from knightly import dashboard, export, notes
from knightly.cache import fen_key
from knightly.config import Config
from knightly.model import Eval, Line
from knightly.stages import extract
from knightly.supervisor import NOTE, Supervisor
from test_core import CFG, seed
from test_supervisor import context

YOURS = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6"]  # you play Black: 2...Nc6
THEIRS = ["e2e4", "e7e5", "g1f3", "d7d6", "d2d4", "e5d4", "f3d4", "g8f6"]  # the master, Black: 2...d6 3.d4 exd4
EVEN = S(30, 100, 800, 100)
BAD = S(250, 600, 380, 20)
TABLE = {
    fen_key(board_at(THEIRS, 3).fen()): Eval(
        20, [Line(EVEN, ["b8c6"]), Line(EVEN, ["d7d6"]), Line(EVEN, ["g8f6"]), Line(BAD, ["f7f6"])]
    ),
    fen_key(board_at(THEIRS, 5).fen()): Eval(20, [Line(EVEN, ["e5d4"]), Line(EVEN, ["b8d7"]), Line(BAD, ["c8g4"])]),
}
ACCOUNTS = {
    "accounts": [{"source": "lichess", "name": "KnightlyMe"}, {"source": "lichess", "name": "Master", "role": "other"}]
}


class StudyTest(unittest.TestCase):
    def setUp(self):
        now = int(time.time())
        self.c = seed(
            self,
            [
                game_from(YOURS, white=False, id="y1", end_ts=now - 600),
                scholar_game(
                    moves=list(THEIRS),
                    user_is_white=False,
                    id="m1",
                    url="https://lichess.org/m1",
                    white="Someone",
                    black="Master",
                    end_ts=now - 300,
                ),
            ],
        )
        self.cfg = Config.from_dict({**CFG, **ACCOUNTS, "guess_from_ply": 2, "guess_line_moves": 2})

    def sup(self, table=TABLE, existing=None):
        return Supervisor(context(self.c, self.cfg, lambda *a: FakeAnalyser(table=table), existing or {}))

    def test_their_move_where_you_played_another(self):
        out = self.sup().run_stage("study")
        (note,) = out.notes
        self.assertEqual(note.key, notes.guess_key("Master", board_at(THEIRS, 3).fen()))
        self.assertEqual(notes.key_from_tags(note.tags), note.key)  # the add-on finds it again by its tag
        self.assertIn("knightly::guess", note.tags)
        self.assertIn("knightly::player::master", note.tags)
        self.assertIn("You played here: Nc6 (1×)", note.notes)
        game = chess.pgn.read_game(io.StringIO(note.pgn))
        self.assertEqual(game.headers["KRKind"], "guess")
        tagged = next(n for n in game.mainline() if "[%kr 1]" in n.comment)
        self.assertEqual(tagged.san(), "d6")
        self.assertIn(1, tagged.nags)  # a good move (!)
        siblings = {v.san(): v.nags for v in tagged.parent.variations[1:]}
        self.assertEqual(set(siblings), {"Nc6", "Nf6"})  # the other good moves; yours (Nc6) among them
        reply = tagged.variations[0]
        self.assertEqual(reply.san(), "d4")  # their opponent's reply, played for you
        self.assertEqual(
            [v.san() for v in reply.variations], ["exd4", "Nd7"]
        )  # their next move, and the other good one
        self.assertEqual(reply.variations[0].variations, [])  # two of their moves: the line ends
        self.assertEqual([k for _s, k, _d in self.c.outbox()], [NOTE])

    def test_judged_once_and_made_again_when_deleted(self):
        (note,) = self.sup().run_stage("study").notes
        self.assertEqual(self.sup().run_stage("study").summary, "no new positions to study")  # waiting in the outbox
        self.c.outbox_done([s for s, *_ in self.c.outbox()])  # dropped, or deleted from the collection later
        self.assertEqual([n.key for n in self.sup().run_stage("study").notes], [note.key])
        self.c.outbox_done([s for s, *_ in self.c.outbox()])
        self.assertEqual(
            self.sup(existing={note.key: note.pgn}).run_stage("study").summary, "no new positions to study"
        )

    def test_a_bad_move_of_theirs_makes_no_card(self):
        k = fen_key(board_at(THEIRS, 3).fen())
        table = {k: Eval(20, [Line(EVEN, ["b8c6"]), Line(BAD, ["d7d6"])])}
        self.assertEqual(self.sup(table).run_stage("study").notes, [])
        self.assertEqual(self.sup().run_stage("study").summary, "no new positions to study")  # rejected: not again

    def test_off_without_other_players(self):
        self.cfg = Config.from_dict({**CFG, "guess_from_ply": 2})
        self.assertEqual(self.sup().run_stage("study").summary, "no other players' games to study")

    def test_a_position_on_a_card_already_is_skipped(self):
        on_card = {"puzzle:3:abc": f'[FEN "{board_at(THEIRS, 3).fen()}"]\n[SetUp "1"]\n\n2... Nc6 {{ [%kr 1] }} *'}
        self.assertEqual(self.sup(existing=on_card).run_stage("study").notes, [])

    def test_manage_leaves_guess_notes_alone(self):
        (note,) = self.sup().run_stage("study").notes
        self.c.outbox_done([s for s, *_ in self.c.outbox()])
        self.cfg = Config.from_dict({**CFG, **ACCOUNTS, "suspend_outdated": True})
        self.sup(existing={note.key: note.pgn, "legacy:9": "1. d4 *"}).run_stage("manage")
        self.assertEqual([d for _s, k, d in self.c.outbox() if k == "suspend"], [["legacy:9"]])


if __name__ == "__main__":
    unittest.main()


class CompareTest(unittest.TestCase):
    """study.compare_others: the other players' moves annotated (their own side code), and the dashboard's
    comparison."""

    def setUp(self):
        StudyTest.setUp(self)

    def annotate(self, **over):
        cfg = Config.from_dict({**CFG, **ACCOUNTS, **over})
        Supervisor(context(self.c, cfg, lambda *a: FakeAnalyser(table=TABLE))).run_stage("annotate")
        return cfg

    def test_off_by_default(self):
        cfg = self.annotate()
        self.assertEqual({side for _, _, side in self.c.annotations()}, {0, 1})  # your moves and your opponents'
        self.assertFalse(dashboard.collect(cfg, self.c).compare)

    def test_their_moves_after_yours(self):
        cfg = self.annotate(compare_others=True)
        have = self.c.annotations()
        self.assertEqual({side for _, _, side in have}, {0, 1, 2})
        # a position both reach is annotated for each side apart: yours are never mixed with theirs
        both = fen_key(board_at(THEIRS, 3).fen())
        self.assertIn((both, 3, 1), have)
        self.assertIn((both, 3, 2), have)
        self.assertEqual(set(have[(both, 3, 2)][1]["lines"]), {"d7d6"})
        st = dashboard.collect(cfg, self.c)
        self.assertTrue(st.compare)
        self.assertEqual((st.others["Master"].games, st.others["Master"].moves), (1, 4))
        self.assertEqual(st.total.moves, 3)  # yours as before
        page = dashboard.render(st)
        self.assertIn("You and other players", page)
        self.assertIn("<th>Master</th>", page)
        # the export grades their moves too
        (g,) = extract.games_of(cfg, self.c, role="other")
        self.assertEqual(len(export.grades_of(g, False, have, 5.0, (2, None))), 4)

    def test_waiting_for_their_annotations(self):
        cfg = Config.from_dict({**CFG, **ACCOUNTS, "compare_others": True})
        page = dashboard.render(dashboard.collect(cfg, self.c))
        self.assertIn("Their moves are annotated after all of yours", page)
