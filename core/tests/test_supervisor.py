"""The stages run by the supervisor, through their tables: the same notes as one update run, and the chaining."""

from __future__ import annotations

import threading
import time
import unittest

from helpers import FRENCH, SICILIAN, FakeAnalyser, S, ScriptedAnalyser, board_at, game_from
from knightly import export, newcards, supervisor, update
from knightly.cache import fen_key
from knightly.config import Config
from knightly.engine.broker import Pool
from knightly.model import NoteSpec
from knightly.supervisor import NEXT, NOTE, STAGES, SUSPEND, Context, Outcome, Supervisor
from test_core import B_MOVES, B_TABLE, CFG, PUNISH_TABLE, SubNoteTest, recent, seed


def note_tuple(n: NoteSpec) -> tuple:
    return (n.key, n.pgn, n.cards, n.notes, tuple(n.tags), n.new_cards)


def context(cache, cfg: Config, factory, existing=None) -> Context:
    return Context(
        cfg=cfg,
        cache=cache,
        pool=Pool(cfg),
        cancel=threading.Event(),
        existing=lambda: existing if existing is not None else {},
        analyser_factory=factory,
    )


def outbox_notes(cache) -> list[NoteSpec]:
    return [NoteSpec(**d) for _seq, kind, d in cache.outbox() if kind == NOTE]


class SameNotesTest(unittest.TestCase):
    """With no limits, running every stage once makes the notes one update run makes."""

    def compare(self, games, factory, **cfg):
        config = Config.from_dict({**CFG, "analysis_minutes": 0, "max_new_cards": 1000, **cfg})
        want = update.run(config, seed(self, games), fetch=False, existing={}, analyser_factory=factory).notes
        c = seed(self, games)
        sup = Supervisor(context(c, config, factory))
        for name in ("manage", "annotate", "select", "build"):  # no extract: the games are there already
            sup.run_stage(name)
        got = outbox_notes(c)
        self.assertTrue(want)
        self.assertEqual(sorted(map(note_tuple, got)), sorted(map(note_tuple, want)))
        return c, got

    def test_one_mistake(self):
        self.compare([recent()], lambda *a: FakeAnalyser(table=PUNISH_TABLE))

    def test_a_tree_with_notes_inside(self):
        table = SubNoteTest("pos").table()
        self.compare([recent(url="https://lichess.org/test0001")], lambda *a: FakeAnalyser(table=table))

    def test_a_similar_position_is_merged(self):
        a = recent()
        b = recent(id="test0002", moves=list(B_MOVES), end_ts=int(time.time()) - 60)

        def an(*_):
            f = FakeAnalyser(table={**PUNISH_TABLE, **B_TABLE})
            f.scores[fen_key(board_at(B_MOVES, 6).fen())] = S(400, 800, 200, 0)
            return f

        self.compare([a, b], an)

    def test_several_games_and_your_opponents(self):
        now = int(time.time())
        g1 = game_from(SICILIAN, white=False, id="g1", end_ts=now - 300)
        g2 = game_from(["d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "g8f6"], white=False, id="g2", end_ts=now - 200)
        script = {"g1": {5: 30, 4: 20}, "g2": {5: 15}}
        self.compare([g1, g2], lambda *a: ScriptedAnalyser([g1, g2], script), include_opponent=True)


class TablesTest(unittest.TestCase):
    def setUp(self):
        self.cfg = Config.from_dict({**CFG, "analysis_minutes": 0, "max_new_cards": 1000})
        self.c = seed(self, [recent()])
        self.sup = Supervisor(context(self.c, self.cfg, lambda *a: FakeAnalyser(table=PUNISH_TABLE)))

    def test_each_stage_reads_the_last_ones_table(self):
        self.assertEqual(self.sup.run_stage("select").progressed, False)  # nothing annotated yet
        ann = self.sup.run_stage("annotate")
        self.assertTrue(ann.progressed)
        self.assertEqual(self.sup.run_stage("annotate").summary, "every position is annotated")
        self.assertTrue(self.sup.run_stage("select").progressed)
        self.assertEqual(len(self.c.candidates()), 1)
        built = self.sup.run_stage("build")
        self.assertEqual((len(built.notes), self.c.candidates()), (1, []))
        self.assertEqual(self.sup.run_stage("build").summary, "no candidates")

    def test_a_completed_game_gives_candidates_before_the_older_games_are_annotated(self):
        # The newest game (1.e4 e5 …, the scholar's mate) is annotated whole. An older game arrives that played
        # 1...c5 in the same position: until it is annotated, that position lacks a line for c5. The newest game is
        # complete all the same (each of its positions has its own move), so its candidate is ranked now.
        self.sup.run_stage("annotate")
        older = recent(
            id="old00001", url="https://lichess.org/old00001", end_ts=int(time.time()) - 7200, moves=SICILIAN[:6]
        )
        self.c.put_games([older], "knightlyme")
        self.assertTrue(self.sup.run_stage("select").progressed)
        self.assertEqual(len(self.c.candidates()), 1)

    def test_a_candidate_on_a_card_already_is_skipped(self):
        self.sup.run_stage("annotate")
        self.sup.run_stage("select")
        self.sup.run_stage("build")
        (note,) = outbox_notes(self.c)
        # The note is in the collection now (the outbox drained), and new settings judge everything again.
        self.c.outbox_done([seq for seq, *_ in self.c.outbox()])
        self.sup.ctx.existing = lambda: {note.key: note.pgn}
        self.sup.ctx.cfg = Config.from_dict({**CFG, "analysis_minutes": 0, "max_new_cards": 1000, "min_loss": 0.5})
        self.sup.run_stage("select")
        self.assertEqual(self.c.candidates(), [])  # its position is on a card: never a candidate again
        self.assertEqual(self.sup.run_stage("build").notes, [])

    def test_notes_in_the_outbox_count_as_on_cards(self):
        self.sup.run_stage("annotate")
        self.sup.run_stage("select")
        self.sup.run_stage("build")
        self.c.add_candidates([row._replace(loss=1.0) for row in self.c.candidates("made")])
        self.assertEqual(self.sup.run_stage("build").notes, [])  # not made twice while waiting in the outbox

    def test_the_card_limit_leaves_candidates_waiting(self):
        g1 = game_from(SICILIAN, white=False, id="g1", end_ts=int(time.time()) - 300)
        g2 = game_from(["d2d4", "d7d5", "c2c4", "e7e6", "b1c3", "g8f6"], white=False, id="g2", end_ts=int(time.time()))
        c = seed(self, [g1, g2])
        cfg = Config.from_dict({**CFG, "analysis_minutes": 0, "max_new_cards": 1})  # one card per note here
        sup = Supervisor(context(c, cfg, lambda *a: ScriptedAnalyser([g1, g2], {"g1": {5: 30}, "g2": {5: 15}})))
        for name in ("annotate", "select"):
            sup.run_stage(name)
        first = sup.run_stage("build")
        self.assertEqual((sum(n.new_cards for n in first.notes), first.more), (1, True))
        second = sup.run_stage("build")  # the next run carries on with the next candidate
        self.assertEqual((sum(n.new_cards for n in second.notes), second.more), (1, False))
        self.assertNotEqual(first.notes[0].key, second.notes[0].key)

    def test_a_game_gets_its_quota_biggest_loss_first(self):
        # Two mistakes of yours in one game, both in the opening: the bigger one first.
        g = game_from(SICILIAN, white=False, id="g1", end_ts=int(time.time()) - 300)
        c = seed(self, [g])
        roots = lambda notes: [n.key.split(":")[1] for n in notes if n.key.split(":")[1] in ("3", "5")]
        config = Config.from_dict({**CFG, "analysis_minutes": 0, "max_new_cards": 1000, "max_opening_puzzles": 1})
        sup = Supervisor(context(c, config, lambda *a: ScriptedAnalyser([g], {"g1": {3: 15, 5: 30}})))
        for name in ("annotate", "select"):
            sup.run_stage(name)
        built = sup.run_stage("build")
        self.assertEqual((roots(built.notes), built.more), (["5"], False))  # the other is capped, not waiting
        self.assertEqual([r.ply for r in c.candidates("capped")], [3])
        self.assertEqual(sup.run_stage("build").notes, [])  # the puzzle on cards counts: still full
        sup.reconfigure(
            Config.from_dict({**config.to_dict(), "select": {**config.to_dict()["select"], "max_opening_puzzles": 2}})
        )
        self.assertEqual(roots(sup.run_stage("build").notes), ["3"])  # room for it now

    def test_opening_puzzles_can_be_turned_off(self):
        g = game_from(SICILIAN, white=False, id="g1", end_ts=int(time.time()) - 300)
        c = seed(self, [g])
        config = Config.from_dict({**CFG, "analysis_minutes": 0, "max_new_cards": 1000, "max_opening_puzzles": 0})
        sup = Supervisor(context(c, config, lambda *a: ScriptedAnalyser([g], {"g1": {3: 15, 5: 30}})))
        for name in ("annotate", "select", "build"):
            sup.run_stage(name)
        self.assertEqual(outbox_notes(c), [])

    def test_a_skipped_game_gives_no_candidates(self):
        for result, skipped in (("1-0", False), ("0-1", True)):  # you play Black: lost, then won
            c = seed(self, [recent(result=result)])
            config = Config.from_dict({**CFG, "skip_rules": ["won"]})
            sup = Supervisor(context(c, config, lambda *a: FakeAnalyser(table=PUNISH_TABLE)))
            sup.run_stage("annotate")
            sup.run_stage("select")
            self.assertEqual(c.candidates() == [], skipped, result)

    def test_out_of_date_notes_go_to_the_outbox(self):
        cfg = Config.from_dict({**CFG, "suspend_outdated": True})
        sup = Supervisor(context(self.c, cfg, lambda *a: FakeAnalyser(table=PUNISH_TABLE), {"legacy:7": "1. e4 *"}))
        sup.run_stage("manage")
        self.assertIn((SUSPEND, ["legacy:7"]), [(k, d) for _s, k, d in self.c.outbox()])
        self.assertEqual(sup.run_stage("manage").summary, "nothing changed")

    def test_a_note_that_never_reached_the_collection_is_made_again(self):
        for n in ("annotate", "select", "build"):
            self.sup.run_stage(n)
        (note,) = outbox_notes(self.c)
        self.assertEqual(self.sup.run_stage("select").summary.split(";")[0], "0 new candidates from 1 game")
        self.c.outbox_done([s for s, *_ in self.c.outbox()])  # dropped (or deleted from the collection later)
        for n in ("manage", "annotate", "select"):
            self.sup.run_stage(n)
        self.assertEqual([n.key for n in self.sup.run_stage("build").notes], [note.key])
        self.assertEqual(self.sup.run_stage("select").summary.split(";")[0], "0 new candidates from 1 game")

    def test_annotating_goes_game_by_game_newest_first(self):
        old = recent(
            id="old00001", url="https://lichess.org/old00001", end_ts=int(time.time()) - 7200, moves=SICILIAN[:4]
        )
        new = recent(
            id="new00001", url="https://lichess.org/new00001", end_ts=int(time.time()) - 3600, moves=SICILIAN[:6]
        )
        c = seed(self, [old, new])
        an = FakeAnalyser(table={})
        Supervisor(context(c, Config.from_dict(CFG), lambda *a: an)).run_stage("annotate")
        last_of_new = fen_key(board_at(SICILIAN, 5).fen())
        self.assertEqual(an.annotated[0], last_of_new)  # the newest game, from its last position
        self.assertEqual({side for _, _, side in c.annotations()}, {0, 1})  # both sides' moves

    def test_annotating_tells_the_next_stages_as_it_goes(self):
        games = [
            recent(id=f"g{i}0000001", url=f"https://lichess.org/g{i}", end_ts=int(time.time()) - 3600 * i, moves=m)
            for i, m in ((1, SICILIAN[:6]), (2, FRENCH))
        ]
        ctx = context(seed(self, games), Config.from_dict(CFG), lambda *a: FakeAnalyser(table={}))
        told: list[str] = []
        ctx.progressed = told.append
        supervisor.run_annotate(ctx, supervisor.Tracker())
        self.assertEqual(told, ["annotate", "annotate"])  # after each game, not only at the end of the run
        told.clear()
        supervisor.run_annotate(ctx, supervisor.Tracker())
        self.assertEqual(told, [])  # nothing new annotated

    def test_annotating_writes_the_grades_into_the_export(self):
        import io
        import tempfile
        from pathlib import Path

        import chess.pgn

        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        cfg = Config.from_dict({**CFG, "export_dir": d.name})
        sup = Supervisor(context(self.c, cfg, lambda *a: FakeAnalyser(table=PUNISH_TABLE)))
        sup.run_stage("annotate")
        game = chess.pgn.read_game(io.StringIO((Path(d.name) / "lichess-KnightlyMe.pgn").read_text()))
        moves = list(game.mainline())
        self.assertEqual([m.comment != "" for m in moves], [True] * 7)  # both sides' moves are annotated
        blunder = moves[5]  # 3...Nf6, missing the mate
        self.assertEqual((blunder.san(), blunder.nags), ("Nf6", {4}))  # ??
        self.assertEqual(blunder.comment, "[%eval #1,20]")  # mate in one for White, from a depth-20 search
        self.assertEqual(moves[1].nags, set())  # a fine move gets no grade
        # Off: the export has the bare moves.
        cfg.annotate.export_annotations = False
        export.export_all(self.c, cfg, d.name)
        game = chess.pgn.read_game(io.StringIO((Path(d.name) / "lichess-KnightlyMe.pgn").read_text()))
        self.assertTrue(all(not m.comment and not m.nags for m in game.mainline()))

    def test_a_full_queue_of_new_cards_makes_none(self):
        self.sup.run_stage("annotate")
        self.sup.run_stage("select")
        newcards.publish(self.c, newcards.Queue(per_day=10, studied=0, waiting=20))  # today's and tomorrow's
        out = self.sup.run_stage("build")
        self.assertEqual((out.notes, out.summary), ([], "enough new cards waiting; 1 candidates waiting"))
        newcards.publish(self.c, newcards.Queue(per_day=10, studied=1, waiting=18))  # one studied: room for one
        self.assertEqual(len(self.sup.run_stage("build").notes), 1)

    def test_no_collection_no_candidates_or_notes(self):
        self.sup.run_stage("annotate")
        self.sup.ctx.existing = lambda: None  # the profile is closing
        self.assertEqual(self.sup.run_stage("select").summary, "no collection")
        self.assertEqual(self.c.candidates(), [])
        self.sup.ctx.existing = dict
        self.sup.run_stage("select")
        self.sup.ctx.existing = lambda: None
        self.assertEqual(self.sup.run_stage("build").summary, "no collection")
        self.assertEqual(self.c.outbox(), [])

    def test_a_note_drained_during_the_snapshot_is_counted(self):
        self.sup.run_stage("annotate")
        self.sup.run_stage("select")
        self.sup.run_stage("build")
        (note,) = outbox_notes(self.c)

        def drained_meanwhile():  # the outbox is written into the collection while the stage reads it
            self.c.outbox_done([seq for seq, *_ in self.c.outbox()])
            return {note.key: note.pgn}

        self.sup.ctx.existing = drained_meanwhile
        notes, have = self.sup.ctx.snapshot()
        self.assertEqual((notes, have), ({note.key: note.pgn}, True))

    def test_a_game_older_than_the_look_back_is_not_gone(self):
        url = "https://lichess.org/old00001"
        legacy = f'[Site "{url}"]\n\n1. e4 *'
        cfg = Config.from_dict({**CFG, "suspend_outdated": True})
        for stored, suspended in ((True, False), (False, True)):
            games = [game_from(SICILIAN, white=False, id="old", url=url, end_ts=int(time.time()) - 400 * 86400)]
            c = seed(self, games if stored else [])
            key = self._old_rules_note(c, legacy)
            sup = Supervisor(context(c, cfg, lambda *a: FakeAnalyser(table=PUNISH_TABLE), {key: legacy}))
            sup.run_stage("manage")
            self.assertEqual(SUSPEND in [k for _s, k, _d in c.outbox()], suspended, f"stored={stored}")

    def _old_rules_note(self, c, pgn: str) -> str:
        from knightly import puzzles
        from knightly.notes import puzzle_key

        key = puzzle_key(fen_key(board_at(SICILIAN, 5).fen()), 5)
        p = puzzles.Puzzle(key=key, fen=board_at(SICILIAN, 5).fen(), ply=5, played="", pgn=pgn, rules=0)
        puzzles.Store(c).put(p)
        return key


class ChainTest(unittest.TestCase):
    def test_stages_run_on_their_threads_in_a_chain(self):
        ran: list[str] = []
        done = {"build": threading.Event(), "manage": threading.Event()}  # the two ends of the chain

        def worker(name, progressed=True):
            def run(ctx, tracker, manual):
                ran.append(name)
                if name in done:
                    done[name].set()
                return Outcome(progressed)

            return run

        cfg = Config.from_dict({**CFG, "update_on_startup": True})
        sup = Supervisor(context(seed(self, []), cfg, None), workers={n: worker(n) for n in STAGES})
        sup.start()
        self.assertTrue(all(e.wait(5) for e in done.values()))
        sup.stop(wait=5)
        self.assertEqual(ran[0], "extract")
        self.assertLess(ran.index("annotate"), ran.index("select"))
        self.assertLess(ran.index("select"), ran.index("build"))
        self.assertIn("manage", ran)
        self.assertEqual(NEXT["extract"], ("manage", "annotate", "study"))

    def test_idle_once_the_chain_an_update_set_off_is_over(self):
        ran: list[str] = []

        def worker(name):
            def run(ctx, tracker, manual):
                time.sleep(0.02)  # a gap a poll of `idle` could fall into, between one stage and the next
                ran.append(name)
                return Outcome(True)

            return run

        sup = Supervisor(context(seed(self, []), Config.from_dict(CFG), None), workers={n: worker(n) for n in STAGES})
        self.assertTrue(sup.idle)
        sup.start(fetch=False)
        sup.update()
        self.assertFalse(sup.idle)
        end = time.monotonic() + 5
        while not sup.idle and time.monotonic() < end:
            time.sleep(0.001)
        sup.stop(wait=5)
        self.assertTrue(sup.idle)
        self.assertEqual(set(ran), set(STAGES))  # idle only after the last stage of the chain, build

    def test_a_failing_callback_leaves_nothing_pending(self):
        def on_done(name, out, error):
            if name == "annotate":
                raise RuntimeError("callback")

        sup = Supervisor(
            context(seed(self, []), Config.from_dict(CFG), None),
            workers={n: (lambda *a: Outcome(True)) for n in STAGES},
            on_done=on_done,
        )
        sup.start(fetch=False)
        for _ in range(2):  # the thread goes on serving: a second run ends too
            sup.trigger("annotate")
            end = time.monotonic() + 5
            while not sup.idle and time.monotonic() < end:
                time.sleep(0.01)
            self.assertTrue(sup.idle)
        sup.stop(wait=None)
        sup.trigger("annotate")  # no thread to run it: not pending
        self.assertTrue(sup.idle)

    def test_a_restart_runs_nothing_unasked_and_the_old_threads_end(self):
        ran: list[str] = []
        sup = Supervisor(
            context(seed(self, []), Config.from_dict(CFG), None),
            workers={n: (lambda ctx, tr, m, n=n: ran.append(n) or Outcome()) for n in STAGES},
        )
        sup.start(fetch=False)
        old = list(sup._threads)
        sup.stop(wait=0)
        sup.start(fetch=False)
        for th in old:
            th.join(5)
            self.assertFalse(th.is_alive())
        time.sleep(0.1)
        self.assertEqual(ran, [])  # stop() woke every thread to end it: the new ones were not asked for anything
        self.assertFalse(sup.ctx.cancel.is_set())  # stop() cancelled the old runs, not the new ones
        self.assertTrue(sup.idle)
        sup.trigger("annotate")
        end = time.monotonic() + 5
        while not sup.idle and time.monotonic() < end:
            time.sleep(0.01)
        sup.stop(wait=None)
        self.assertEqual(ran.count("annotate"), 1)  # one thread serves it, not the old one too

    def test_select_runs_while_annotate_is_still_running(self):
        selected = threading.Event()
        seen: list[bool] = []

        def annotate(ctx, tracker, manual):
            ctx.progressed("annotate")  # some games are done; the run goes on
            seen.append(selected.wait(5))
            return Outcome(False)

        def select(ctx, tracker, manual):
            selected.set()
            return Outcome(False)

        cfg = Config.from_dict({**CFG, "update_on_startup": False})
        workers = {**{n: (lambda *a: Outcome()) for n in STAGES}, "annotate": annotate, "select": select}
        sup = Supervisor(context(seed(self, []), cfg, None), workers=workers)
        sup.start()
        sup.trigger("annotate")
        self.assertTrue(selected.wait(5))
        time.sleep(0.1)
        sup.stop(wait=5)
        self.assertEqual(seen, [True])

    def test_nothing_new_stops_the_chain(self):
        ran: list[str] = []
        idle = threading.Event()

        def run(name):
            def f(ctx, tracker, manual):
                ran.append(name)
                if name == "annotate":
                    idle.set()
                return Outcome(False)

            return f

        cfg = Config.from_dict({**CFG, "update_on_startup": False})
        sup = Supervisor(context(seed(self, []), cfg, None), workers={n: run(n) for n in STAGES})
        sup.start()
        time.sleep(0.2)
        self.assertEqual(ran, [])  # nothing at start when not asked
        sup.update()
        self.assertTrue(idle.wait(5))
        time.sleep(0.2)
        self.assertEqual(ran.count("select"), 1)  # once a session, for the candidates left from the last one
        idle.clear()
        sup.update()
        self.assertTrue(idle.wait(5))
        time.sleep(0.2)
        sup.stop(wait=5)
        self.assertEqual(ran.count("select"), 1)  # annotate wrote nothing: select isn't woken again

    def test_a_failing_stage_is_reported_and_the_others_go_on(self):
        seen = []

        def boom(ctx, tracker, manual):
            raise RuntimeError("no engine")

        sup = Supervisor(
            context(seed(self, []), Config.from_dict(CFG), None),
            workers={**{n: (lambda *a: Outcome()) for n in STAGES}, "annotate": boom},
            on_done=lambda name, out, err: seen.append((name, err)),
        )
        sup.run_all()
        self.assertIn(("annotate", "no engine"), seen)
        self.assertIn(("build", ""), seen)

    def test_keep_annotating_runs_again_while_work_is_left(self):
        passes = []
        enough = threading.Event()

        def annotate(ctx, tracker, manual):
            passes.append(ctx.background)
            if len(passes) == 3:
                enough.set()
            return Outcome(True, more=len(passes) < 3)

        cfg = Config.from_dict({**CFG, "update_on_startup": False, "keep_annotating": True})
        workers = {**{n: (lambda *a: Outcome()) for n in STAGES}, "annotate": annotate}
        sup = Supervisor(context(seed(self, []), cfg, None), workers=workers)
        sup.start()
        sup.trigger("annotate")
        self.assertTrue(enough.wait(5))
        time.sleep(0.1)
        sup.stop(wait=5)
        self.assertEqual(passes, [False, True, True])  # the first pass at its own priority, then low priority

    def test_cancel_stops_keeping_on_until_the_next_update(self):
        cfg = Config.from_dict({**CFG, "update_on_startup": False, "keep_annotating": True})
        sup = Supervisor(context(seed(self, []), cfg, None), workers={n: (lambda *a: Outcome()) for n in STAGES})
        sup.state["annotate"].last = Outcome(True, more=True)
        sup._keep_on()
        self.assertTrue(sup.keeping)
        sup.cancel_running()
        self.assertFalse(sup.keeping)
        sup.update()
        self.assertTrue(sup.keeping)
        sup.state["annotate"].last = Outcome(True, more=False)  # everything annotated: nothing to keep on with
        self.assertFalse(sup.keeping)
        sup.stop()

    def test_new_settings_run_only_the_stages_they_concern(self):
        cfg = Config.from_dict({**CFG, "update_on_startup": False})
        sup = Supervisor(context(seed(self, []), cfg, None), workers={n: (lambda *a: Outcome()) for n in STAGES})
        woken = lambda: {n for n, e in sup._wake.items() if e.is_set()}
        sup.reconfigure(Config.from_dict({**CFG, "update_on_startup": False, "deck": "x"}))
        self.assertEqual(woken(), set())  # the deck is the add-on's
        sup.reconfigure(Config.from_dict({**CFG, "update_on_startup": False, "max_new_cards": 3}))
        self.assertEqual(woken(), {"annotate", "select", "build"})
        for e in sup._wake.values():
            e.clear()
        sup.reconfigure(Config.from_dict({**CFG, "update_on_startup": False, "max_new_cards": 3, "history_days": 9}))
        self.assertEqual(woken(), {"extract"})
        self.assertEqual(sup.ctx.cfg.extract.history_days, 9)
        for e in sup._wake.values():
            e.clear()
        trees_off = {**CFG, "update_on_startup": False, "max_new_cards": 3, "history_days": 9, "solution_trees": False}
        sup.reconfigure(Config.from_dict(trees_off))
        self.assertEqual(woken(), {"build", "manage"})  # not what a candidate is; the repair depends on the trees


if __name__ == "__main__":
    unittest.main()
