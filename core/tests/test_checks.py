"""The engine checks (checks.py) and their MCP server (mcp_server.py): each answer equals the core's own function for
the same inputs, the add-on's cache is only read, the engine is reused, and a busy engine is said, not waited on."""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import chess
import chess.engine
from helpers import PUZZLE_EVAL, FakeAnalyser, FakeAnalysis, S, board_at
from knightly import checks
from knightly.cache import SqliteCache, fen_key
from knightly.config import Config
from knightly.engine.broker import Pool
from knightly.model import Eval, Line, Score


def chess_score_cp(cp: int) -> Score:
    return Score(cp=cp)


from knightly.select import grade_position

FIXTURES = Path(__file__).parent / "fixtures"
NOTE_PGN = (FIXTURES / "generated_note.pgn").read_text(encoding="utf-8")
KEY = "puzzle:5:abcdef123456"
SCHOLAR = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"]
PUZZLE = board_at(SCHOLAR, 5)  # Black to move: Nf6?? allows Qxf7#; g6, Qe7, Qf6 hold


def tmpdir(test: unittest.TestCase) -> Path:
    d = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, d, True)
    return Path(d)


def cache_at(test: unittest.TestCase, path: Path) -> SqliteCache:
    c = SqliteCache(path)
    test.addCleanup(c.close)
    return c


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Proc:
    """A Stockfish process, scripted: every search reports `moves` (best first) at `depth`, and is counted."""

    def __init__(self, moves=("e2e4", "d2d4", "g1f3"), depth=12):
        self.options: dict = {}
        self.moves, self.depth = moves, depth
        self.searches: list[tuple[chess.engine.Limit, int]] = []

    def analysis(self, board, limit, multipv, root_moves=None):
        self.searches.append((limit, multipv))
        legal = [m.uci() for m in board.legal_moves]
        order = [m for m in self.moves if m in legal] + [m for m in legal if m not in self.moves]
        infos = []
        for k, move in enumerate(order[:multipv], start=1):
            infos.append(
                {
                    "depth": self.depth,
                    "multipv": k,
                    "pv": [chess.Move.from_uci(move)],
                    "score": chess.engine.PovScore(chess.engine.Cp(30 - 10 * k), chess.WHITE),
                    "wdl": chess.engine.PovWdl(chess.engine.Wdl(300 - 50 * k, 650, 50 + 50 * k), chess.WHITE),
                }
            )
        return FakeAnalysis(infos)

    def quit(self):
        pass


def checker(test, cache=None, proc=None, table=None, **kw) -> checks.Checker:
    cfg = Config()
    cache = cache or cache_at(test, tmpdir(test) / "c.sqlite")
    if proc is not None:
        pool = Pool(cfg)
        pool.inject(proc)
        return checks.Checker(cfg, cache, pool=pool, **kw)
    fake = FakeAnalyser(table={fen_key(PUZZLE.fen()): PUZZLE_EVAL} if table is None else table)
    return checks.Checker(cfg, cache, analyser_factory=lambda c: fake, **kw)


class ReadOnlyTest(unittest.TestCase):
    """The add-on's cache is read, never written: what the checks compute goes into their own."""

    def setUp(self):
        d = tmpdir(self)
        self.shared_path = d / "addon.sqlite"
        shared = SqliteCache(self.shared_path)
        shared.put_eval("shared-pos", Eval(20, [Line(S(10, 400, 500, 100), ["e2e4"])]))
        shared.publish_notes({KEY: NOTE_PGN})
        shared.close()
        self.before = digest(self.shared_path)
        self.overlay = checks.Overlay(cache_at(self, d / "own.sqlite"), checks.ReadOnlyCache(self.shared_path))
        self.addCleanup(self.overlay.close)

    def test_reads_come_from_the_shared_cache_and_writes_go_to_its_own(self):
        self.assertEqual(self.overlay.get_eval("shared-pos", 20).depth, 20)
        self.overlay.put_eval("new-pos", Eval(15, [Line(S(0, 0, 1000, 0), ["e2e4"])]))
        self.overlay.put_game_eval("new-pos", 1, {"x": 1})
        self.assertEqual(self.overlay.get_eval("new-pos").depth, 15)
        self.assertEqual(self.overlay.own.get_eval("new-pos").depth, 15)
        self.assertIsNone(self.overlay.shared.get_eval("new-pos"))
        self.assertEqual(self.overlay.published_notes(), {KEY: NOTE_PGN})
        self.overlay.close()
        self.assertEqual(digest(self.shared_path), self.before)

    def test_the_shared_cache_refuses_writes(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.overlay.shared.put_eval("x", Eval(1, []))

    def test_a_full_search_lands_in_the_checks_cache_only(self):
        ch = checker(self, cache=self.overlay, proc=Proc())
        ch.analyse(chess.STARTING_FEN, depth=12, multipv=99)
        key = fen_key(chess.STARTING_FEN)
        self.assertIsNotNone(self.overlay.own.get_eval(key, 12))
        self.assertIsNone(self.overlay.shared.get_eval(key))
        self.overlay.close()
        self.assertEqual(digest(self.shared_path), self.before)

    def test_a_schema_change_while_open_answers_nothing(self):
        self.assertEqual(self.overlay.get_eval("shared-pos", 20).depth, 20)
        db = sqlite3.connect(self.shared_path)  # the add-on, updated, migrates its cache
        db.execute("UPDATE kv SET value='99' WHERE key='schema'")
        db.commit()
        db.close()
        self.assertIsNone(self.overlay.get_eval("shared-pos", 20))
        self.assertIsNone(self.overlay.published_notes())

    def test_a_passing_error_is_said_not_hidden(self):
        self.assertEqual(self.overlay.get_eval("shared-pos", 20).depth, 20)  # connected
        locked = sqlite3.OperationalError("database is locked")
        with (
            mock.patch.object(checks, "_stored_schema", side_effect=locked),
            self.assertRaises(sqlite3.OperationalError),
        ):
            self.overlay.published_notes()

    def test_the_exact_depth_from_the_shared_cache(self):
        key = fen_key(chess.STARTING_FEN)
        own_deep = Eval(24, [Line(S(25, 300, 650, 50), [m.uci()], 24) for m in chess.Board().legal_moves])
        self.overlay.own.put_eval(key, own_deep)
        db = SqliteCache(self.shared_path)  # the add-on searched it at 18
        db.put_eval(key, Eval(18, [Line(S(20, 290, 660, 50), [m.uci()], 18) for m in chess.Board().legal_moves]))
        db.close()
        proc = Proc()
        out = checker(self, cache=self.overlay, proc=proc).grade(chess.STARTING_FEN, depth=18)
        self.assertEqual((out["depth"], proc.searches), (18, []))

    def test_write_cache_stops_when_the_addon_migrates(self):
        guard = checks.SchemaGuard(self.shared_path)
        self.addCleanup(guard.close)
        guard.put_eval("p", Eval(9, [Line(S(0, 0, 1000, 0), ["e2e4"])]))
        db = sqlite3.connect(self.shared_path)
        db.execute("UPDATE kv SET value='99' WHERE key='schema'")
        db.commit()
        db.close()
        with self.assertRaises(checks.Unusable):
            guard.put_eval("q", Eval(9, [Line(S(0, 0, 1000, 0), ["e2e4"])]))
        self.assertTrue(checker(self, cache=checks.SchemaGuard(self.shared_path)).writes_shared)

    def test_a_locked_schema_read_is_said(self):
        locked = sqlite3.OperationalError("database is locked")
        with (
            mock.patch.object(checks, "_stored_schema", side_effect=locked),
            self.assertRaises(sqlite3.OperationalError),
        ):
            checks.schema_of(self.shared_path)

    def test_not_a_database(self):
        junk = tmpdir(self) / "junk.sqlite"
        junk.write_bytes(b"not sqlite at all" * 100)
        self.assertIsNone(checks.schema_of(junk))
        overlay = checks.Overlay(cache_at(self, tmpdir(self) / "own.sqlite"), checks.ReadOnlyCache(junk))
        self.assertIsNone(overlay.get_eval("x"))

    def test_a_missing_cache_is_not_created(self):
        missing = tmpdir(self) / "none.sqlite"
        with self.assertRaises(checks.Unusable):
            checks.ReadOnlyCache(missing).get_eval("x")
        self.assertFalse(missing.exists())

    def test_a_missing_or_older_shared_cache_answers_nothing(self):
        d = tmpdir(self)
        old = d / "old.sqlite"
        db = sqlite3.connect(old)  # an older add-on's cache: another schema, evals in another shape
        db.executescript(
            "CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL); INSERT INTO kv VALUES ('schema', '3');"
            "CREATE TABLE evals (fen_key TEXT, engine TEXT, data TEXT); INSERT INTO evals VALUES ('x', 'sf', '{}');"
        )
        db.commit()
        db.close()
        for shared in (d / "none.sqlite", old):
            overlay = checks.Overlay(cache_at(self, d / f"own-{shared.stem}.sqlite"), checks.ReadOnlyCache(shared))
            self.assertIsNone(overlay.get_eval("x"))
            self.assertEqual((overlay.outbox(), overlay.published_notes()), ([], None))
            with self.assertRaisesRegex(ValueError, "no card"):
                checker(self, cache=overlay).card(PUZZLE.fen())
        self.assertFalse((d / "none.sqlite").exists())


class AnalyseTest(unittest.TestCase):
    def test_lines_with_the_side_to_moves_win_rate(self):
        proc = Proc()
        out = checker(self, proc=proc).analyse(chess.STARTING_FEN, depth=12, multipv=2)
        self.assertEqual([l["move"] for l in out["lines"]], ["e4", "d4"])
        first = out["lines"][0]
        self.assertEqual(first["wdl"], [250, 650, 100])  # White to move: White's own view
        self.assertEqual(first["win"], 57.5)
        self.assertEqual(first["eval"], "0.20")
        self.assertEqual((out["depth"], out["from"]), (12, "stockfish"))
        limit, multipv = proc.searches[0]
        self.assertEqual((limit.depth, limit.nodes, multipv), (12, None, 2))

    def test_black_to_move_sees_its_own_win_rate(self):
        b = chess.Board()
        b.push_uci("e2e4")
        out = checker(self, proc=Proc(moves=("e7e5",))).analyse(b.fen(), depth=12)
        self.assertEqual(out["lines"][0]["wdl"], [100, 650, 250])
        self.assertEqual(out["lines"][0]["win"], 42.5)

    def test_a_node_limit_is_passed_on(self):
        proc = Proc()
        checker(self, proc=proc).analyse(chess.STARTING_FEN, nodes=30000)
        limit, _ = proc.searches[0]
        self.assertEqual((limit.depth, limit.nodes), (None, 30000))

    def test_the_memory_gives_the_callers_fen_and_is_bounded(self):
        ch = checker(self, proc=Proc())
        ch.analyse(chess.STARTING_FEN, depth=12)
        other_counters = chess.STARTING_FEN.replace(" 0 1", " 4 9")
        self.assertEqual(ch.analyse(other_counters, depth=12)["fen"], other_counters)
        with mock.patch.object(checks, "MEMO_SIZE", 2):
            for d in (10, 11, 13):
                ch.analyse(chess.STARTING_FEN, depth=d)
        self.assertEqual(len(ch._memo), 2)

    def test_one_engine_and_no_second_search_for_the_same_question(self):
        proc = Proc()
        ch = checker(self, proc=proc)
        ch.analyse(chess.STARTING_FEN, depth=12)
        again = ch.analyse(chess.STARTING_FEN, depth=12)
        self.assertEqual(len(proc.searches), 1)
        self.assertEqual(again["from"], "memory")
        self.assertEqual(ch.pool.started, 0)  # the injected process: none started

    def test_a_cached_search_with_too_few_lines_is_searched_again(self):
        c = cache_at(self, tmpdir(self) / "c.sqlite")
        c.put_eval(fen_key(chess.STARTING_FEN), Eval(20, [Line(S(25, 300, 650, 50), ["d2d4"], 20)]))
        proc = Proc()
        out = checker(self, cache=c, proc=proc).analyse(chess.STARTING_FEN, depth=12, multipv=3)
        self.assertEqual((out["from"], len(out["lines"]), len(proc.searches)), ("stockfish", 3, 1))

    def test_a_search_cut_short_is_neither_saved_nor_remembered(self):
        c = cache_at(self, tmpdir(self) / "c.sqlite")

        class Cut(Proc):  # stopped by the time cap: fewer lines than asked, a depth short
            def analysis(self, board, limit, multipv, root_moves=None):
                a = Proc.analysis(self, board, limit, multipv)
                return FakeAnalysis(a.infos[: multipv - 2])

        proc = Cut(depth=9)
        ch = checker(self, cache=c, proc=proc)
        ch.analyse(chess.STARTING_FEN, depth=12, multipv=99)
        self.assertIsNone(c.get_eval(fen_key(chess.STARTING_FEN)))
        ch.analyse(chess.STARTING_FEN, depth=12, multipv=99)
        self.assertEqual(len(proc.searches), 2)

    def test_a_search_stopped_by_the_time_cap_is_not_remembered(self):
        proc = Proc()
        ch = checker(self, proc=proc)
        with mock.patch.object(checks, "FULL_SEARCH_SECONDS", 0):
            ch.analyse(chess.STARTING_FEN, nodes=1000)
            ch.analyse(chess.STARTING_FEN, nodes=1000)
        self.assertEqual(len(proc.searches), 2)

    def test_a_line_without_wdl_has_none(self):
        line = checks._line(chess.Board(), Line(chess_score_cp(20), ["e2e4"]))
        self.assertEqual((line["wdl"], line["win"]), (None, None))

    def test_a_cached_full_search_answers_without_the_engine(self):
        c = cache_at(self, tmpdir(self) / "c.sqlite")
        c.put_eval(fen_key(chess.STARTING_FEN), Eval(20, [Line(S(25, 300, 650, 50), ["d2d4"], 20)]))
        proc = Proc()
        out = checker(self, cache=c, proc=proc).analyse(chess.STARTING_FEN, depth=18)
        self.assertEqual((out["from"], out["lines"][0]["move"], out["depth"]), ("cache", "d4", 20))
        self.assertEqual(proc.searches, [])

    def test_a_finished_game_and_bad_input(self):
        mate = board_at(SCHOLAR, 7)
        self.assertEqual(checker(self, proc=Proc()).analyse(mate.fen())["over"], "checkmate")
        for bad in ({"depth": 0}, {"nodes": -5}, {"multipv": 0}):
            with self.assertRaises(ValueError):
                checker(self, proc=Proc()).analyse(mate.fen(), **bad)
        with self.assertRaises(ValueError):
            checker(self).grade(mate.fen(), depth=99)
        with self.assertRaises(ValueError):
            checker(self, proc=Proc()).analyse("not a fen")
        with self.assertRaises(ValueError):
            checker(self, proc=Proc()).analyse(chess.STARTING_FEN, depth=0)


class GradeTest(unittest.TestCase):
    def test_equals_grade_position(self):
        out = checker(self).grade(PUZZLE.fen())
        graded, _ = grade_position(PUZZLE, FakeAnalyser(table={fen_key(PUZZLE.fen()): PUZZLE_EVAL}), Config())
        want = sorted(((g.move, g.nag, round(g.loss, 2)) for g in graded), key=lambda t: t[2])
        self.assertEqual([(m["uci"], m["nag"], m["loss"]) for m in out["moves"]], want)
        by = {m["move"]: m for m in out["moves"]}
        self.assertEqual({m for m, g in by.items() if g["accepted"]}, {"g6", "Qe7", "Qf6"})
        self.assertEqual((by["Nf6"]["symbol"], by["Nf6"]["accepted"]), ("??", False))
        self.assertEqual(out["rules"]["good_move"], Config().annotate.good_move)

    def test_the_depth_reached_is_reported(self):
        cut = dataclasses.replace(PUZZLE_EVAL, depth=9)  # a search cut short by the time cap
        out = checker(self, table={fen_key(PUZZLE.fen()): cut}).grade(PUZZLE.fen(), depth=20)
        self.assertEqual((out["depth"], out["depth_asked"]), (9, 20))

    def test_a_shallower_depth_is_searched_though_a_deeper_search_is_cached(self):
        c = cache_at(self, tmpdir(self) / "c.sqlite")
        deep = Eval(18, [Line(S(25, 300, 650, 50), [m.uci()], 18) for m in chess.Board().legal_moves])
        c.put_eval(fen_key(chess.STARTING_FEN), deep)
        proc = Proc(depth=10)
        ch = checker(self, cache=c, proc=proc)
        self.assertEqual(ch.grade(chess.STARTING_FEN, depth=10)["depth"], 10)
        self.assertEqual([(lim.depth, n) for lim, n in proc.searches], [(10, 20)])
        ch.grade(chess.STARTING_FEN, depth=10)  # searched apart once: remembered
        self.assertEqual(len(proc.searches), 1)
        self.assertEqual(ch.grade(chess.STARTING_FEN, depth=18)["depth"], 18)  # the cached one, as asked
        self.assertEqual(ch.grade(chess.STARTING_FEN)["depth"], 18)  # the settings' depth: deeper is fine
        self.assertEqual(len(proc.searches), 1)
        self.assertEqual(c.get_eval(fen_key(chess.STARTING_FEN)).depth, 18)  # the deeper search is kept

    def test_the_depth_asked_is_the_search_depth(self):
        seen = []

        def factory(cfg):
            seen.append(cfg.annotate.sf_depth)
            return FakeAnalyser(table={fen_key(PUZZLE.fen()): PUZZLE_EVAL})

        ch = checks.Checker(Config(), cache_at(self, tmpdir(self) / "c.sqlite"), analyser_factory=factory)
        ch.grade(PUZZLE.fen(), depth=22)
        ch.grade(PUZZLE.fen())
        self.assertEqual(seen, [22, Config().annotate.sf_depth])

    def test_with_a_real_analyser_the_full_search_is_one_search_then_cached(self):
        proc = Proc()
        ch = checker(self, proc=proc)
        first = ch.grade(chess.STARTING_FEN, depth=12)
        ch.grade(chess.STARTING_FEN, depth=12)
        self.assertEqual(len(first["moves"]), 20)
        self.assertEqual([(lim.depth, n) for lim, n in proc.searches], [(12, 20)])


class CardTest(unittest.TestCase):
    def published(self, notes=None, outbox=()):
        c = cache_at(self, tmpdir(self) / "c.sqlite")
        c.publish_notes({KEY: NOTE_PGN} if notes is None else notes)
        for spec in outbox:
            c.outbox_put("note", spec)
        return c

    def test_by_key(self):
        out = checker(self, cache=self.published()).card(KEY)
        first, second = out["cards"]
        self.assertEqual((first["note"], first["card"], first["fen"]), (KEY, 1, PUZZLE.fen()))
        self.assertEqual(first["accepted"], ["g6", "Qe7", "Qf6"])
        played = first["candidates"][0]
        self.assertEqual((played["move"], played["symbol"], played["played"]), ("Nf6", "??", True))
        self.assertEqual(first["tree_nodes"], 0)  # one-move answers; Nf6's line is card 2, not a tree
        self.assertEqual((second["card"], second["accepted"]), (2, ["Qxf7#"]))
        self.assertEqual([c["played"] for c in second["candidates"]], [False, False])  # the punishment's answer

    def test_the_punishments_tree_is_counted(self):
        pgn = (
            "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nd4 $4 { [%kr 1] } ( 3... Nf6 $1 ) "
            "4. Nxe5 $1 { [%kr 2] } ( 4. Nxd4 $1 exd4 5. O-O ) 4... Qg5 5. Nxf7 Qxg2 *"
        )
        first, second = checks.cards_of(pgn)
        self.assertEqual(
            {c["move"]: (c["tree_nodes"], c["played"]) for c in first.candidates}, {"Nd4": (0, True), "Nf6": (0, False)}
        )  # Nd4's line is card 2, not a tree
        self.assertEqual(
            {c["move"]: (c["tree_nodes"], c["played"]) for c in second.candidates},
            {"Nxe5": (3, False), "Nxd4": (2, False)},
        )
        self.assertEqual(second.to_json()["tree_nodes"], 5)

    def test_by_position_and_from_the_outbox(self):
        c = self.published(notes={}, outbox=[{"key": KEY, "pgn": NOTE_PGN, "card_ids": {}}])
        out = checker(self, cache=c).card(PUZZLE.fen())
        self.assertEqual([(x["note"], x["card"]) for x in out["cards"]], [(KEY, 1)])

    def test_tree_size(self):
        pgn = NOTE_PGN.replace(
            "( 3... g6 $1\n{ [%eval -0.30] } )", "( 3... g6 $1 { [%eval -0.30] } 4. Qf3 Nf6 5. Ne2 )"
        )
        self.assertNotEqual(pgn, NOTE_PGN)
        card = checks.cards_of(pgn)[0]
        self.assertEqual({c["move"]: c["tree_nodes"] for c in card.candidates}["g6"], 3)
        self.assertEqual(card.to_json()["tree_nodes"], 3)

    def test_unknown(self):
        with self.assertRaisesRegex(ValueError, "no card"):
            checker(self, cache=self.published()).card(chess.STARTING_FEN)
        with self.assertRaisesRegex(ValueError, "no note with key 'puzzle:12:deadbeef'"):
            checker(self, cache=self.published()).card("puzzle:12:deadbeef")

    def test_every_game_of_a_note(self):
        second = NOTE_PGN.replace("[%kr 1]", "[%kr 3]").replace("[%kr 2]", "[%kr 4]")
        cards = checks.cards_of(NOTE_PGN + "\n\n" + second)
        self.assertEqual([c.number for c in cards], [1, 2, 3, 4])

    def test_recheck_the_same(self):
        out = checker(self, cache=self.published()).card(KEY, depth=20)
        recheck = out["cards"][0]["recheck"]
        self.assertTrue(recheck["same"], recheck)

    def test_recheck_lists_the_differences(self):
        lines = list(PUZZLE_EVAL.lines)
        lines[2] = Line(S(80, 200, 800, 0), ["d8f6", "b1c3"])  # Qf6 now loses ~12 points for Black: ?
        lines.insert(0, Line(S(-40, 40, 860, 100), ["h7h6"]))  # and h6 is a good move the card lacks
        table = {fen_key(PUZZLE.fen()): dataclasses.replace(PUZZLE_EVAL, lines=lines)}
        recheck = checker(self, cache=self.published(), table=table).card(KEY, depth=20)["cards"][0]["recheck"]
        self.assertFalse(recheck["same"])
        self.assertIn(
            {"move": "Qf6", "card": "!", "now": "?", "loss": 13.0, "what": "no longer accepted"},
            recheck["changes"],
        )
        self.assertEqual([m["move"] for m in recheck["accepted_not_on_card"]], ["h6"])


HOLD = """
import sys, time
from knightly import locks
with locks.hold(locks.STOCKFISH):
    print("held", flush=True)
    time.sleep(30)
"""


class CloseTest(unittest.TestCase):
    def test_close_stops_the_search_and_closes_everything(self):
        c = cache_at(self, tmpdir(self) / "c.sqlite")
        started = threading.Event()

        class Slow(Proc):
            def analysis(self, board, limit, multipv, root_moves=None):
                started.set()
                infos = [Proc.analysis(self, board, limit, multipv).infos[0]] * 2000
                return FakeAnalysis(infos, on_info=lambda *_: time.sleep(0.005))

        ch = checker(self, cache=c, proc=Slow())
        fut = ch.submit(ch.analyse, chess.STARTING_FEN, 12)
        self.assertTrue(started.wait(5))
        t0 = time.monotonic()
        ch.close()
        self.assertLess(time.monotonic() - t0, 3)
        with self.assertRaises(checks.Cancelled):
            fut.result()

    def test_an_interrupt_between_start_and_running_is_kept(self):
        from concurrent.futures import Future

        ch = checker(self, proc=Proc())
        self.addCleanup(ch.close)
        fut = Future()
        fut.set_running_or_notify_cancel()  # the worker took it, the call hasn't said so yet
        fut.knightly_call = token = object()
        ch.interrupt(fut)
        self.assertIn(token, ch._interrupted)
        fut.add_done_callback(lambda _: ch._forget(token))  # as `submit` wires it
        fut.set_result(None)
        self.assertNotIn(token, ch._interrupted)

    def test_interrupt_stops_the_running_call_only(self):
        started = threading.Event()

        class Slow(Proc):
            def analysis(self, board, limit, multipv, root_moves=None):
                started.set()
                infos = [Proc.analysis(self, board, limit, multipv).infos[0]] * 2000
                return FakeAnalysis(infos, on_info=lambda *_: time.sleep(0.005))

        class SlowOnce(Slow):
            def analysis(self, board, limit, multipv, root_moves=None):
                if started.is_set():
                    return Proc.analysis(self, board, limit, multipv)
                return super().analysis(board, limit, multipv)

        ch = checker(self, proc=SlowOnce())
        self.addCleanup(ch.close)
        slow = ch.submit(ch.analyse, chess.STARTING_FEN, 12)
        queued = ch.submit(ch.analyse, chess.STARTING_FEN, 12, None, 2)
        self.assertTrue(started.wait(5))
        ch.interrupt(queued)  # not running yet: dropped, the running one goes on
        self.assertTrue(queued.cancelled())
        self.assertFalse(slow.done())
        ch.interrupt(slow)
        with self.assertRaises(checks.Cancelled):
            slow.result(5)
        self.assertEqual(ch.submit(ch.analyse, chess.STARTING_FEN, None, 5000).result(10)["from"], "stockfish")


class BusyTest(unittest.TestCase):
    """Another process searching: the call says so after `wait` seconds instead of hanging."""

    def setUp(self):
        d = tmpdir(self)
        patch = mock.patch.dict(os.environ, {"KNIGHTLY_LOCK_DIR": str(d)})
        patch.start()
        self.addCleanup(patch.stop)
        env = {**os.environ, "PYTHONPATH": str(Path(checks.__file__).parents[1])}
        self.other = subprocess.Popen([sys.executable, "-c", HOLD], stdout=subprocess.PIPE, env=env, text=True)
        self.addCleanup(self.other.wait)
        self.addCleanup(self.other.kill)
        self.assertEqual(self.other.stdout.readline().strip(), "held")

    def test_busy_after_the_wait(self):
        proc = Proc()
        ch = checker(self, proc=proc, wait=0.3)
        t0 = time.monotonic()
        with self.assertRaisesRegex(checks.Busy, f"process {self.other.pid}"):
            ch.analyse(chess.STARTING_FEN, depth=12)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(proc.searches, [])

    def test_a_cached_full_search_grades_without_waiting(self):
        c = cache_at(self, tmpdir(self) / "c.sqlite")
        c.put_eval(fen_key(PUZZLE.fen()), PUZZLE_EVAL)
        ch = checks.Checker(Config(), c, wait=30, analyser_factory=lambda cfg: FakeAnalyser(table={}))
        t0 = time.monotonic()
        out = ch.grade(PUZZLE.fen(), depth=20)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(out["depth"], 20)
        self.assertIn("Qe7", [m["move"] for m in out["moves"] if m["accepted"]])

    def test_close_stops_a_wait_for_the_lock(self):
        ch = checker(self, proc=Proc(), wait=30)
        fut = ch.submit(ch.analyse, chess.STARTING_FEN, 12)
        time.sleep(0.5)  # waiting for the other process
        t0 = time.monotonic()
        ch.close()
        self.assertLess(time.monotonic() - t0, 5)
        with self.assertRaises(checks.Cancelled):
            fut.result()

    def test_cached_answers_still_work(self):
        c = cache_at(self, tmpdir(self) / "c.sqlite")
        c.put_eval(fen_key(chess.STARTING_FEN), Eval(20, [Line(S(25, 300, 650, 50), ["d2d4"], 20)]))
        out = checker(self, cache=c, proc=Proc(), wait=0.3).analyse(chess.STARTING_FEN)
        self.assertEqual(out["from"], "cache")


@unittest.skipUnless(importlib.util.find_spec("mcp"), "the mcp package (knightly[mcp]) is not installed")
class ServerTest(unittest.TestCase):
    def call(self, server, name, args):
        """The tool's answer as a client gets it, through the protocol (in memory)."""
        from mcp.client import Client

        async def go():
            async with Client(server) as client:
                return await client.call_tool(name, args)

        return asyncio.run(go())

    def answer(self, server, name, args):
        res = self.call(server, name, args)
        self.assertFalse(res.is_error, res)
        return json.loads(res.content[0].text)

    def test_the_tools_answer_as_the_checker(self):
        from knightly import mcp_server

        c = cache_at(self, tmpdir(self) / "c.sqlite")
        c.publish_notes({KEY: NOTE_PGN})
        server = mcp_server.build(checker(self, cache=c))
        tools = {t.name: t for t in asyncio.run(server.list_tools())}
        self.assertEqual(set(tools), {"analyse", "grade", "card"})
        self.assertTrue(all(t.annotations.read_only_hint for t in tools.values()))
        shared = mcp_server.build(checker(self, cache=checks.SchemaGuard(c.path)))
        self.assertFalse(any(t.annotations.read_only_hint for t in asyncio.run(shared.list_tools())))
        self.assertEqual(self.answer(server, "grade", {"fen": PUZZLE.fen()}), checker(self).grade(PUZZLE.fen()))
        self.assertEqual(self.answer(server, "card", {"ref": KEY})["cards"][0]["accepted"], ["g6", "Qe7", "Qf6"])

    def test_errors_are_tool_errors(self):
        from knightly import mcp_server

        server = mcp_server.build(checker(self))
        res = self.call(server, "grade", {"fen": "nonsense"})
        self.assertTrue(res.is_error)
        self.assertIn("not a FEN", res.content[0].text)


@unittest.skipUnless(importlib.util.find_spec("mcp"), "the mcp package (knightly[mcp]) is not installed")
class CliTest(unittest.TestCase):
    def addon(self, schema: int | None) -> Path:
        d = tmpdir(self)
        (d / "config.json").write_text("{}")
        (d / "user_files").mkdir()
        if schema is not None:
            db = sqlite3.connect(d / "user_files" / "cache.sqlite")
            db.executescript("CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);")
            db.execute("INSERT INTO kv VALUES ('schema', ?)", (str(schema),))
            db.commit()
            db.close()
        return d

    def test_write_cache_needs_the_addon(self):
        from knightly import cli

        own = tmpdir(self) / "own.sqlite"
        with mock.patch("sys.stderr"):
            self.assertEqual(cli.main(["mcp", "--cache", str(own), "--write-cache", "--stockfish", "x"]), 2)
        self.assertFalse(own.exists())

    def test_bad_threads_and_cache_paths_are_said(self):
        from knightly import cli

        d = tmpdir(self)
        with mock.patch("sys.stderr"):
            self.assertEqual(cli.main(["mcp", "--cache", str(d / "x.sqlite"), "--threads", "-1"]), 2)
            self.assertEqual(cli.main(["mcp", "--cache", str(d / "x.sqlite"), "--wait", "-1"]), 2)
            (d / "dir.sqlite").mkdir()  # not a file SQLite can open
            self.assertEqual(cli.main(["mcp", "--cache", str(d / "dir.sqlite"), "--stockfish", "x"]), 2)

    def test_write_cache_refuses_another_schema(self):
        from knightly import cli
        from knightly.cache import SCHEMA_VERSION

        for schema in (SCHEMA_VERSION - 1, None):
            d = self.addon(schema)
            path = d / "user_files" / "cache.sqlite"
            before = digest(path) if path.exists() else None
            own = str(tmpdir(self) / "own.sqlite")
            with mock.patch("sys.stderr"):
                code = cli.main(["mcp", "--addon", str(d), "--cache", own, "--write-cache", "--stockfish", "x"])
            self.assertEqual(code, 2)
            self.assertEqual(digest(path) if path.exists() else None, before)


def stockfish() -> str:
    from knightly.engine.discover import discover

    return next((e.path for e in discover()), "")


@unittest.skipUnless(stockfish(), "no Stockfish on this machine")
class RealStockfishTest(unittest.TestCase):
    """The criteria of #115 with the real engine: one process across calls, the second call from the cache."""

    def test_reuse(self):
        cfg = Config()
        cfg.engine.stockfish_path, cfg.engine.threads = stockfish(), 2
        d = tmpdir(self)
        with mock.patch.dict(os.environ, {"KNIGHTLY_LOCK_DIR": str(d)}):
            ch = checks.Checker(cfg, cache_at(self, d / "c.sqlite"))
            self.addCleanup(ch.close)
            fen = PUZZLE.fen()
            t0 = time.monotonic()
            first = ch.grade(fen, depth=12)
            t1 = time.monotonic()
            again = ch.grade(fen, depth=12)
            t2 = time.monotonic()
            ch.analyse(fen, depth=12, multipv=3)  # answered from the full search
            self.assertEqual(ch.pool.started, 1)
            self.assertLessEqual(t2 - t1, 0.1 * (t1 - t0))
            self.assertEqual(first["moves"], again["moves"])
            self.assertIn("Qxf7#", [m["move"] for m in ch.grade(board_at(SCHOLAR, 6).fen(), depth=12)["moves"]])


if __name__ == "__main__":
    unittest.main()
