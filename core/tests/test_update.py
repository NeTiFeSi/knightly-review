"""The one-shot update (update.run): the supervisor's stages in turn, the notes returned and taken off the outbox.

The puzzle records the cache keeps stand in for the collection: a note made once is kept up to date, not made again.
"""

from __future__ import annotations

import threading
import time
import unittest

from helpers import (
    FRENCH,
    PUZZLE_FEN,
    SCHOLAR_MOVES,
    SICILIAN,
    FakeAnalyser,
    S,
    ScriptedAnalyser,
    board_at,
    game_from,
    scholar_game,
)
from knightly import http, puzzles, update
from knightly.cache import fen_key
from knightly.config import Config
from knightly.model import Eval, Line
from test_core import B_MOVES, B_TABLE, CFG, PUNISH_TABLE, recent, seed, tmpcache


def cfg(**over) -> Config:
    return Config.from_dict({**CFG, "analysis_minutes": 0, "max_new_cards": 1000, "min_games": 0, **over})


def run(c, config, analyser=None, **kw):
    """No download (the games are in the cache); one analyser object, so its records span the stages."""
    factory = (lambda *a: analyser) if analyser is not None else (lambda *a: FakeAnalyser(table=PUNISH_TABLE))
    return update.run(config, c, fetch=False, analyser_factory=factory, **kw)


class UpdateTest(unittest.TestCase):
    def test_the_notes_come_back_and_leave_the_outbox(self):
        c = seed(self, [recent()])
        res = run(c, cfg())
        self.assertEqual(len(res.notes), 1)
        self.assertEqual(res.new_cards, res.notes[0].new_cards)
        self.assertTrue(res.finished)
        self.assertFalse(res.cancelled)
        self.assertEqual(c.outbox(), [])  # handed to the caller, not left for a collection
        self.assertGreater(res.analysed_positions, 0)

    def test_nothing_is_made_twice_on_the_next_run(self):
        c = seed(self, [recent()])
        run(c, cfg())
        again = run(c, cfg())
        self.assertEqual(again.notes, [])
        self.assertTrue(again.finished)

    def test_a_mistake_is_one_note_with_two_puzzles(self):
        res = run(seed(self, [recent()]), cfg())
        (note,) = res.notes
        self.assertEqual(
            (note.key, note.new_cards, note.cards), (puzzles.puzzle_key(PUZZLE_FEN, 5), 2, "{{c1::1::1}} {{c2::2::2}}")
        )
        self.assertEqual(res.new_cards, 2)
        self.assertTrue(note.notes.startswith("Opening · <a href"))

    def test_rated_only_leaves_out_casual_games_already_downloaded(self):
        casual = run(seed(self, [recent(rated=False)]), cfg(rated_only=True))
        self.assertEqual(casual.notes, [])
        rated = run(seed(self, [recent(rated=True)]), cfg(rated_only=True))
        self.assertEqual(len(rated.notes), 1)

    def test_no_second_puzzle_when_the_reply_is_unknown(self):
        res = update.run(cfg(), seed(self, [recent()]), fetch=False, analyser_factory=FakeAnalyser)
        self.assertEqual([(n.new_cards, n.cards) for n in res.notes], [(1, "{{c1::1::1}}")])

    def test_old_cards_keep_their_positions_off_the_list(self):
        c = seed(self, [recent()])
        old = "1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 { [%kr 1] } 4. Qxf7# *"
        puzzles.Store(c).put(puzzles.Puzzle(key="lichess:test0001:opening", fen=PUZZLE_FEN, ply=5, pgn=old))
        res = update.run(cfg(), c, fetch=False, analyser_factory=FakeAnalyser)
        self.assertEqual(res.notes, [])

    def test_game_by_game_newest_first_and_the_card_cap(self):
        now = int(time.time())
        sic = game_from(SICILIAN, white=False, id="s1", end_ts=now - 100)
        fr = game_from(FRENCH, white=False, id="f1", end_ts=now - 200)
        script = {"s1": {5: 30}, "f1": {1: 20}}
        res = run(seed(self, [sic, fr]), cfg(max_new_cards=5), analyser=ScriptedAnalyser([sic, fr], script))
        # The Sicilian game is newer: its ply 5 comes before the French game's ply 1.
        self.assertEqual([n.key.split(":")[1] for n in res.notes], ["5", "1"])
        one = run(seed(self, [sic, fr]), cfg(max_new_cards=1), analyser=ScriptedAnalyser([sic, fr], script))
        self.assertEqual([n.key.split(":")[1] for n in one.notes], ["5"])
        self.assertFalse(one.finished)  # stopped by the card cap, not because nothing was left

    def test_opponent_mistakes_come_with_their_game(self):
        table = dict(PUNISH_TABLE)
        table[fen_key(board_at(SCHOLAR_MOVES, 2).fen())] = Eval(
            20, [Line(S(30, 100, 850, 50), ["g1f3", "b8c6"]), Line(S(-200, 0, 600, 400), ["d1h5", "b8c6"])]
        )
        an = lambda *a: FakeAnalyser(table=table)
        ours = update.run(cfg(), seed(self, [recent()]), fetch=False, analyser_factory=an)
        self.assertEqual([n.key.split(":")[1] for n in ours.notes], ["5"])
        both = update.run(cfg(include_opponent=True), seed(self, [recent()]), fetch=False, analyser_factory=an)
        self.assertEqual(
            [(n.key.split(":")[1], "knightly::opponent" in n.tags) for n in both.notes], [("5", False), ("2", True)]
        )  # in the game, the bigger loss first

    def test_repeated_positions_update_the_notes_stats(self):
        a, b = recent(), recent(id="test0002", end_ts=int(time.time()) - 60)
        c = seed(self, [a])
        first = run(c, cfg())
        self.assertNotIn("Played before", first.notes[0].notes)
        c.put_games([b], "knightlyme")
        res = run(c, cfg())
        (changed,) = res.notes
        self.assertEqual((changed.key, changed.new_cards, res.new_cards), (first.notes[0].key, 0, 0))
        self.assertIn("2 games reached this position · White 2 (100%)", changed.notes)
        self.assertIn('<div class="kr-stats" data-card="1">', changed.notes)
        self.assertIn("After the mistake: 2 games reached this position", changed.notes)
        self.assertEqual(changed.pgn, first.notes[0].pgn)
        self.assertEqual(changed.tags, first.notes[0].tags)

    def test_a_similar_position_comments_on_the_old_puzzle_instead_of_a_new_note(self):
        a = recent()
        b = recent(id="test0002", moves=list(B_MOVES), end_ts=int(time.time()) - 60)
        table = {**PUNISH_TABLE, **B_TABLE}

        def an(*_):
            f = FakeAnalyser(table=table)
            f.scores[fen_key(board_at(B_MOVES, 6).fen())] = S(400, 800, 200, 0)
            return f

        c = seed(self, [a])
        first = update.run(cfg(), c, fetch=False, analyser_factory=an)
        key = first.notes[0].key
        c.put_games([b], "knightlyme")
        res = update.run(cfg(), c, fetch=False, analyser_factory=an)
        (changed,) = res.notes
        self.assertEqual((changed.key, res.new_cards), (key, 0))
        self.assertIn("<b>Similar positions</b>", changed.notes)
        self.assertIn("g6 would also be a good move if the white bishop on c4 was on b5.", changed.notes)
        self.assertIn("Nf6 would still be a bad move if the white bishop on c4 was on b5.", changed.notes)

    def test_a_similar_position_in_the_same_run_rewrites_the_note_just_made(self):
        a = recent()
        b = recent(id="test0002", moves=list(B_MOVES), end_ts=int(time.time()) - 7200)  # older: built after a

        def an(*_):
            f = FakeAnalyser(table={**PUNISH_TABLE, **B_TABLE})
            f.scores[fen_key(board_at(B_MOVES, 6).fen())] = S(400, 800, 200, 0)
            return f

        res = update.run(cfg(), seed(self, [a, b]), fetch=False, analyser_factory=an)
        self.assertEqual(
            [(n.key, n.new_cards) for n in res.notes],
            [(puzzles.puzzle_key(PUZZLE_FEN, 5), 2), (puzzles.puzzle_key(PUZZLE_FEN, 5), 0)],
        )
        self.assertIn("would also be a good move", res.notes[-1].notes)
        self.assertNotIn("would also be a good move", res.notes[0].notes)

    def test_newest_game_gets_a_shared_mistake(self):
        now = int(time.time())
        old_li = scholar_game(id="old", end_ts=now - 7200)
        new_cc = scholar_game(source="chesscom", id="new", end_ts=now - 60)
        c = tmpcache(self)
        c.put_games([old_li], "knightlyme")
        c.put_games([new_cc], "knightlyme")
        res = update.run(cfg(), c, fetch=False, analyser_factory=FakeAnalyser)
        self.assertEqual(len(res.notes), 1)
        self.assertIn(new_cc.url, res.notes[0].pgn)  # made from the newest game that played it

    def test_too_few_games_wait_and_say_so(self):
        res = run(seed(self, [recent()]), cfg(min_games=100, small_base="ask"))
        self.assertEqual(res.notes, [])
        self.assertTrue(any("games annotated" in w for w in res.warnings))
        self.assertTrue(res.finished)

    def test_a_small_base_can_go_on_with_yours(self):
        res = run(seed(self, [recent()]), cfg(min_games=100, small_base="mine"))
        self.assertEqual(len(res.notes), 1)

    def test_the_time_runs_out_before_any_stage(self):
        # the clock is past the deadline from the first look: nothing runs, and the run is not finished
        ticks = iter([0.0] + [1000.0] * 50)
        res = run(seed(self, [recent()]), cfg(analysis_minutes=1), clock=lambda: next(ticks))
        self.assertEqual((res.notes, res.finished), ([], False))

    def test_cancel(self):
        ev = threading.Event()
        ev.set()
        self.assertTrue(run(seed(self, [recent()]), cfg(), cancel=ev).cancelled)

    def test_cancel_during_a_stage(self):
        class Cancelling(FakeAnalyser):
            def evaluate(self, board):
                raise http.Cancelled()

        res = update.run(cfg(), seed(self, [recent()]), fetch=False, analyser_factory=lambda *a: Cancelling())
        self.assertTrue(res.cancelled)

    def test_progress_reports_the_positions(self):
        events = []
        run(seed(self, [recent()]), cfg(max_new_cards=3), progress=lambda *e: events.append(e))
        pos = [(d, t) for s, d, t, _ in events if s == "positions"]
        self.assertTrue(pos)
        self.assertTrue(all(0 <= d <= t for d, t in pos))

    def test_a_run_reports_consistent_stages(self):
        c = seed(self, [recent()])
        stages, trackers = [], []

        def on_tracker(t):
            trackers.append(t)
            t.listen(lambda s: stages.append((s.stage, s.done, s.total)))

        res = update.run(
            Config.from_dict(dict(**CFG)),
            c,
            fetch=False,
            analyser_factory=lambda *a: FakeAnalyser(table=PUNISH_TABLE),
            on_tracker=on_tracker,
        )
        self.assertEqual(res.new_cards, 2)
        self.assertTrue(stages)
        self.assertTrue(all(d <= tot for _, d, tot in stages if tot))
        snaps = [t.snapshot() for t in trackers]
        self.assertTrue(any((s.found, s.want) == (2, 10) for s in snaps))  # the cards made, of the limit


class PipelineTest(unittest.TestCase):
    """The ply-by-ply rules, run through the stages (annotate scans, select ranks, build confirms)."""

    def mine(self, games, script, **over):
        an = ScriptedAnalyser(games, script)
        return run(seed(self, games), cfg(**over), analyser=an), an

    def test_the_newest_game_comes_first_and_small_losses_are_dropped(self):
        now = int(time.time())  # recent: the look-back (history_days) keeps the games in
        g1 = game_from(SICILIAN, white=False, id="g1", end_ts=now - 300)
        g2 = game_from(["d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "g8f6"], white=False, id="g2", end_ts=now - 200)
        g3 = game_from(["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"], white=False, id="g3", end_ts=now - 100)
        res, an = self.mine([g1, g2, g3], {"g1": {5: 30}, "g2": {5: 15}, "g3": {5: 0.2}})
        key = lambda g: fen_key(board_at(g.moves, 5).fen())
        self.assertTrue(all(key(g) in an.annotated for g in (g1, g2, g3)))  # every position gets the annotation search
        self.assertIn(key(g1), an.searched)  # the two real losses get the full search
        self.assertIn(key(g2), an.searched)
        self.assertNotIn(key(g3), an.searched)  # 0.2 % is nothing: the scan rules it out
        self.assertEqual(
            [n.key for n in res.notes][:2], [puzzles.puzzle_key(board_at(g.moves, 5).fen(), 5) for g in (g2, g1)]
        )  # the newer game first, though its loss is smaller
        self.assertEqual(len(res.notes), 2)

    def test_a_game_without_mistakes_is_only_scanned(self):
        g = game_from(SICILIAN, white=False, id="g1", end_ts=int(time.time()) - 300)
        res, an = self.mine([g], {"g1": {}})
        mine_plies = [fen_key(board_at(g.moves, p).fen()) for p in range(len(g.moves)) if p % 2 == 1]
        self.assertTrue(set(mine_plies) <= set(an.annotated))  # your positions are annotated (and the others')
        self.assertEqual(an.searched, [])  # nothing is worth the full search
        self.assertEqual(res.notes, [])


class GameNagsTest(unittest.TestCase):
    def test_game_nags_grade_every_move(self):
        from helpers import PUZZLE_EVAL, WHITE_MATES
        from knightly.select import game_nags

        cfg_ = Config.from_dict({"lichess_user": "KnightlyMe", "stockfish_path": "x"})
        g = scholar_game()
        after = fen_key(board_at(SCHOLAR_MOVES, 6).fen())  # Nf6 allows mate: the search after the move shows it
        table = {PUZZLE_FEN: PUZZLE_EVAL, after: Eval(depth=20, lines=[Line(WHITE_MATES, ["h5f7"])])}
        nags = game_nags(g, FakeAnalyser(table=table), cfg_)
        self.assertEqual(nags[5], 4)  # Nf6??; (the scripted one-line mate position also reads as an only move)
        seen = []
        game_nags(g, FakeAnalyser(), cfg_, progress=lambda i, n: seen.append((i, n)))
        self.assertEqual(seen, [(i, 7) for i in range(7)])  # one report before each position
        # Black's only good move at the puzzle position: marked as a singular move.
        table = {
            PUZZLE_FEN: Eval(
                depth=20,
                lines=[
                    Line(S(-30, 50, 850, 100), ["g8f6", "h5f7"]),
                    Line(S(300, 490, 500, 10), ["g7g6", "h5f3"]),
                    Line(S(300, 490, 500, 10), ["d8e7", "b1c3"]),
                ],
            )
        }
        g2 = scholar_game(moves=SCHOLAR_MOVES[:5] + ["g8f6"])
        self.assertEqual(game_nags(g2, FakeAnalyser(table=table), cfg_), {5: 8})


if __name__ == "__main__":
    unittest.main()


class FullSearchFake(FakeAnalyser):
    """The fake engine as the real one is for a scripted position: its full search lists every legal move (the
    moves the script does not name are losing), and its probe keeps the partial lines it has (see engine/analyse.py)."""

    def evaluate(self, board):
        ev = super().evaluate(board)
        if fen_key(board.fen()) not in self.table or board.is_game_over():
            return ev
        have = {l.moves[0] for l in ev.lines if l.moves}
        extra = [Line(S(-800, 0, 0, 1000), [m.uci()]) for m in board.legal_moves if m.uci() not in have]
        return Eval(ev.depth, list(ev.lines) + extra, ev.source)


class EveryMoveReachesTheUserTest(unittest.TestCase):
    """What the user gets: in every note the update makes, at each position the card asks the user about (a
    position with replies written under it), every legal move of that position is written. A position the tree
    stops at is a leaf, so the card never asks about it."""

    def assert_complete(self, notes, test):
        import io

        import chess
        import chess.pgn

        self.checked = 0
        for note in notes:
            game = chess.pgn.read_game(io.StringIO(note.pgn))
            stack = [game]
            while stack:
                node = stack.pop()
                stack.extend(node.variations)
                if "[%kr" not in node.comment or node.parent is None:
                    continue
                root = node.parent  # the card's position: its alternatives (every legal move of it) are the answers
                solver = root.board().turn
                self.checked += 1
                legal = {m.uci() for m in root.board().legal_moves}
                test.assertEqual({v.move.uci() for v in root.variations}, legal, root.board().fen())
                for v in root.variations:
                    self._check(root.board(), v, solver, test)
        test.assertGreater(self.checked, 0)  # not vacuous: some asked-about position was checked

    def _check(self, before, node, solver, test):
        after = before.copy()
        after.push(node.move)
        if after.turn == solver and node.variations:  # the card asks the user about this position
            self.checked += 1
            legal = {m.uci() for m in after.legal_moves}
            written = {v.move.uci() for v in node.variations}
            test.assertEqual(written, legal, after.fen())
        for v in node.variations:
            self._check(after, v, solver, test)

    def test_every_position_the_card_asks_about_has_every_legal_move(self):
        res = run(seed(self, [recent()]), cfg(), FullSearchFake(table=PUNISH_TABLE))
        self.assertGreater(len(res.notes), 0)
        self.assert_complete(res.notes, self)
