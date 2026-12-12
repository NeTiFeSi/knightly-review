from __future__ import annotations

import io
import json
import multiprocessing
import os
import re
import stat
import sys
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path

import chess
import chess.pgn
from helpers import (
    FIXTURES,
    FRENCH,
    PUZZLE_FEN,
    SCHOLAR_MOVES,
    SCHOLAR_SCORES,
    SICILIAN,
    WHITE_MATES,
    FakeAnalyser,
    FakeAnalysis,
    FakeResponse,
    FakeSession,
    S,
    board_at,
    game_from,
    scholar_game,
    score_for,
    sf_info,
)
from knightly import (
    http,
    notes,
    openings,
    phases,
    progress,
    puzzles,
    similar,
    sources,
    stats,
    statsview,
    update,
)
from knightly.cache import SqliteCache, fen_key
from knightly.config import Config
from knightly.engine import discover, install
from knightly.model import Eval, Game, Line, NoWdl, Score
from knightly.progress import Tracker
from knightly.select import (
    BLUNDER,
    BRILLIANT,
    DUBIOUS,
    GOOD,
    INTERESTING,
    MISTAKE,
    NEUTRAL,
    SINGULAR,
    Graded,
    build_card,
    build_punish,
    grade,
)
from knightly.sources import chesscom, lichess

GOLDEN = FIXTURES / "generated_note.pgn"
GOLDEN_SUB = FIXTURES / "generated_sub_note.pgn"  # a note made from a position inside a mistake's tree


def division_games() -> list[tuple[str, list[str], tuple]]:
    """Finished Lichess games with the division Lichess gave them: (id, UCI moves, (middle, end))."""
    out = []
    for d in json.loads((FIXTURES / "lichess_divisions.json").read_text()):
        b, uci = chess.Board(), []
        for san in d["moves"].split():
            m = b.parse_san(san)
            uci.append(m.uci())
            b.push(m)
        out.append((d["id"], uci, tuple(d["division"])))
    return out


def tmpcache(test: unittest.TestCase) -> SqliteCache:
    d = tempfile.TemporaryDirectory()
    test.addCleanup(d.cleanup)
    c = SqliteCache(Path(d.name) / "c.sqlite")
    test.addCleanup(c.close)
    return c


class ModelTest(unittest.TestCase):
    def test_win_pct_is_wdl_expectation(self):
        s = S(36, 73, 923, 4)  # Stockfish 19, start position
        self.assertAlmostEqual(s.win_pct(), 53.45)
        self.assertAlmostEqual(s.win_pct(False), 46.55)
        self.assertEqual(Score(mate=2, wdl=(1000, 0, 0)).win_pct(False), 0)
        with self.assertRaises(NoWdl):
            Score(cp=50).win_pct()

    def test_eval_text(self):
        self.assertEqual(Score(cp=17).pgn(), "0.17")
        self.assertEqual(Score(cp=-150).pgn(), "-1.50")
        self.assertEqual(Score(mate=-3).pgn(), "#-3")

    def test_json_roundtrips(self):
        g = scholar_game()
        self.assertEqual(Game.from_json(json.loads(json.dumps(g.to_json()))), g)
        self.assertEqual(Game.from_json({**g.to_json(), "site_evals": [{"cp": 1}]}), g)  # old cache rows
        s = S(-20, 55, 850, 95)
        self.assertEqual(Score.from_json(json.loads(json.dumps(s.to_json()))), s)

    def test_user_result(self):
        self.assertEqual(scholar_game().user_result(), 0)
        self.assertEqual(scholar_game(result="0-1").user_result(), 1)
        self.assertEqual(scholar_game(result="1/2-1/2").user_result(), 0.5)


def _writer(path: str, worker: int) -> None:
    c = SqliteCache(path)
    for i in range(150):
        c.put_eval(f"pos{worker}-{i}", Eval(10, [Line(Score(cp=i), ["e2e4"])]))
        c.set(f"k{worker}-{i}", i)
    c.close()


class CacheTest(unittest.TestCase):
    def test_harder_search_wins(self):
        c = tmpcache(self)
        c.put_eval("p", Eval(20, [Line(S(10, 1, 998, 1), ["e2e4"])]))
        c.put_eval("p", Eval(13, [Line(S(99, 1, 998, 1), ["d2d4"])]))  # a shallower search never replaces it
        self.assertEqual(c.get_eval("p", min_effort=13).score, S(10, 1, 998, 1))
        self.assertIsNone(c.get_eval("p", min_effort=21))  # searched less deep than asked
        self.assertIsNone(c.get_eval("none"))
        c.put_eval("p", Eval(25, [Line(S(5, 1, 998, 1), ["e2e4"]), Line(S(1, 1, 998, 1), ["d2d4"])]))
        self.assertEqual(len(c.get_eval("p", min_effort=25).lines), 2)

    def test_scans(self):
        c = tmpcache(self)
        one = lambda cp, mv: Eval(10, [Line(S(cp, 1, 998, 1), [mv])])
        top2 = Eval(10, [one(10, "e2e4").lines[0], one(5, "d2d4").lines[0]])
        c.put_scan("p", {"": one(10, "e2e4"), "d2d4": one(5, "d2d4"), "*2": top2})
        self.assertEqual(set(c.get_scan("p", ["", "d2d4", "a2a3"], 10)), {"", "d2d4"})  # a2a3 was never scanned
        self.assertEqual(len(c.get_scan("p", ["*2"], 10)["*2"].lines), 2)  # the top two lines are kept together
        self.assertEqual(c.get_scan("p", ["d2d4"], 11), {})  # scanned less deep than asked
        c.put_scan("p", {"": Eval(8, one(99, "d2d4").lines)})  # a shallower scan never replaces it
        self.assertEqual(c.get_scan("p", [""], 10)[""].lines[0].moves, ["e2e4"])
        self.assertEqual(c.get_scan("p", [], 10), {})

    def test_old_cache_is_dropped(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = Path(d.name) / "old.sqlite"
        c = SqliteCache(path)
        g = scholar_game()
        c.put_games([g], "knightlyme")
        c.put_eval("p", Eval(30, [Line(Score(cp=10), ["e2e4"])]))
        c.put_analysis(g, [{"cp": 1}])
        c.set("schema", 4)  # the version before scans
        c.close()
        c = SqliteCache(path)
        self.addCleanup(c.close)
        self.assertIsNone(c.get_eval("p"))  # searches of the old kind can't stand for the new ones
        self.assertIsNone(c.get_analysis(g))
        self.assertEqual(c.games("lichess", "knightlyme"), [g])  # games are kept

    def test_games_and_analysis(self):
        c = tmpcache(self)
        g = scholar_game()
        self.assertEqual(c.put_games([g, g], "knightlyme"), 1)
        self.assertEqual(c.games("lichess", "KnightlyMe"), [g])
        self.assertIsNone(c.get_analysis(g))
        c.put_analysis(g, [{"cp": 1}])
        self.assertEqual(c.get_analysis(g), [{"cp": 1}])

    def test_threads_and_processes(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = str(Path(d.name) / "shared.sqlite")
        SqliteCache(path).close()
        ctx = multiprocessing.get_context("spawn")
        procs = [ctx.Process(target=_writer, args=(path, w)) for w in range(2)]
        threads = [threading.Thread(target=_writer, args=(path, w)) for w in range(2, 4)]
        for p in procs + threads:
            p.start()
        for p in procs + threads:
            p.join(60)
        self.assertTrue(all(p.exitcode == 0 for p in procs))
        c = SqliteCache(path)
        self.addCleanup(c.close)
        for w in range(4):
            self.assertEqual(c.get(f"k{w}-149"), 149)
            self.assertEqual(c.get_eval(f"pos{w}-7").score.cp, 7)


class HttpTest(unittest.TestCase):
    def test_waits_on_429_then_succeeds(self):
        s = FakeSession([("x", [FakeResponse(429, headers={"Retry-After": "0"}), FakeResponse(200, b"ok")])])
        waits = []
        r = http.get(s, "https://x", on_wait=waits.append)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(waits, [0.0])

    def test_gives_up(self):
        s = FakeSession([("x", FakeResponse(429, headers={"Retry-After": "0"}))])
        with self.assertRaises(http.RateLimited):
            http.get(s, "https://x", retries=1)

    def test_cancel_during_wait(self):
        s = FakeSession([("x", FakeResponse(429))])
        ev = threading.Event()
        ev.set()
        with self.assertRaises(http.Cancelled):
            http.get(s, "https://x", cancel=ev)


class LichessTest(unittest.TestCase):
    def setUp(self):
        self.lines = (FIXTURES / "lichess_games.ndjson").read_text().splitlines()

    def test_parse(self):
        g = lichess.parse_game(json.loads(self.lines[0]), "knightlyme")
        self.assertEqual((g.source, g.id), ("lichess", "game0000"))
        self.assertFalse(g.user_is_white)
        self.assertTrue(g.url.endswith("/black"))
        self.assertEqual(g.result, "0-1")
        self.assertEqual(g.moves[:2], ["e2e4", "c7c5"])
        self.assertIsNone(lichess.parse_game(json.loads(self.lines[0]), "someoneelse"))
        self.assertIsNone(lichess.parse_game({**json.loads(self.lines[0]), "variant": "chess960"}, "knightlyme"))

    def test_fetch_is_incremental(self):
        c = tmpcache(self)
        body = ("\n".join(self.lines) + "\n").encode()
        s = FakeSession([("/api/games/user/", FakeResponse(200, body))])
        self.assertEqual(lichess.fetch(c, "KnightlyMe", session=s, time_classes=["blitz", "rapid"]), 2)
        params = s.requests[0][1]["params"]
        self.assertEqual(params["perfType"], "blitz,rapid")
        self.assertNotIn("evals", params)  # Lichess's evals have no WDL; the local engine does all analysis
        newest = max(json.loads(l)["createdAt"] for l in self.lines)
        self.assertEqual(c.get("cursor:lichess:knightlyme"), newest + 1)
        self.assertEqual(lichess.fetch(c, "KnightlyMe", session=s, time_classes=["blitz", "rapid"]), 0)  # stored
        self.assertEqual(s.requests[1][1]["params"]["since"], newest + 1)

    def test_game_still_being_played_is_fetched_once_it_ends(self):
        c = tmpcache(self)
        older, newer = sorted((json.loads(l) for l in self.lines), key=lambda d: d["createdAt"])
        playing = {**older, "status": "started"}
        gone = {**playing, "id": "gone0000", "createdAt": older["createdAt"] - 1}
        first = "".join(json.dumps(d) + "\n" for d in (gone, playing, newer)).encode()
        stream = [FakeResponse(200, first), FakeResponse(200, b""), FakeResponse(200, b"")]
        by_id = [
            FakeResponse(200, (json.dumps(playing) + "\n").encode()),  # still going on; "gone0000" not listed
            FakeResponse(200, (json.dumps(older) + "\n").encode()),  # it ended
        ]
        s = FakeSession([("/api/games/user/", stream), ("/api/games/export/_ids", by_id)])
        self.assertEqual(lichess.fetch(c, "KnightlyMe", session=s), 1)  # only the finished one
        self.assertEqual(s.requests[0][1]["params"]["ongoing"], "true")
        self.assertEqual(c.get("cursor:lichess:knightlyme"), newer["createdAt"] + 1)  # the cursor moves on
        self.assertEqual(c.get("ongoing:lichess:knightlyme"), sorted(["gone0000", older["id"]]))
        self.assertEqual(len(s.requests), 1)  # nothing to look up yet: they were just listed
        self.assertEqual(lichess.fetch(c, "KnightlyMe", session=s), 0)
        self.assertEqual(s.requests[1][1]["params"]["since"], newer["createdAt"] + 1)
        self.assertIn("_ids", s.requests[2][0])
        self.assertEqual(s.requests[2][1]["data"], ",".join(sorted(["gone0000", older["id"]])))
        self.assertEqual(c.get("ongoing:lichess:knightlyme"), [older["id"]])  # the deleted game is dropped
        self.assertEqual(lichess.fetch(c, "KnightlyMe", session=s), 1)  # it ended: stored now
        self.assertEqual(s.requests[4][1]["data"], older["id"])
        self.assertEqual(c.get("ongoing:lichess:knightlyme"), [])
        self.assertEqual({g.id for g in c.games("lichess", "KnightlyMe")}, {older["id"], newer["id"]})

    def test_time_classes_lichess_does_not_have_change_nothing_there(self):
        c = tmpcache(self)
        s = FakeSession([("/api/games/user/", FakeResponse(200, b""))])
        lichess.fetch(c, "KnightlyMe", session=s, time_classes=["blitz"])
        self.assertFalse(lichess.needs_backfill(c, "KnightlyMe", 90, ["blitz", "daily"]))
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", 90, ["blitz", "bullet"]))

    def test_cursor_from_an_older_version_is_fetched_again_once(self):
        c = tmpcache(self)
        body = ("\n".join(self.lines) + "\n").encode()
        s = FakeSession([("/api/games/user/", FakeResponse(200, body))])
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30)
        floor = c.get("floor:lichess:knightlyme")
        c.set("refetched_ongoing:lichess:knightlyme", None)  # as an older version left it
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30)
        self.assertLessEqual(abs(s.requests[1][1]["params"]["since"] - floor), 5000)  # the whole look-back again
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30)
        self.assertGreater(s.requests[2][1]["params"]["since"], floor + 5000)  # then incremental

    def test_wider_filters_fetch_the_look_back_again(self):
        c = tmpcache(self)
        body = ("\n".join(self.lines) + "\n").encode()
        s = FakeSession([("/api/games/user/", FakeResponse(200, body))])
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30, time_classes=["blitz"], rated_only=True)
        floor = c.get("floor:lichess:knightlyme")
        self.assertFalse(lichess.needs_backfill(c, "KnightlyMe", 30, ["blitz"], True))
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", 30, ["blitz", "rapid"], True))  # a new time control
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", 30, ["blitz"], False))  # casual games too
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", 30, None, True))  # every time control
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30, time_classes=["blitz"])
        self.assertNotIn("rated", s.requests[1][1]["params"])
        self.assertLessEqual(abs(s.requests[1][1]["params"]["since"] - floor), 5000)  # the whole look-back again
        self.assertFalse(lichess.needs_backfill(c, "KnightlyMe", 30, ["blitz"], False))
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30, time_classes=["blitz"], rated_only=True)
        self.assertGreater(s.requests[2][1]["params"]["since"], floor + 5000)  # narrower: incremental

    def test_all_time_and_growing_look_back(self):
        c = tmpcache(self)
        body = ("\n".join(self.lines) + "\n").encode()
        s = FakeSession([("/api/games/user/", FakeResponse(200, body))])
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", 90))  # nothing fetched yet
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30)
        self.assertGreater(s.requests[0][1]["params"]["since"], 0)
        self.assertNotIn("max", s.requests[0][1]["params"])
        self.assertFalse(lichess.needs_backfill(c, "KnightlyMe", 30))
        self.assertFalse(lichess.needs_backfill(c, "KnightlyMe", 10))
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", 0))
        # All time: starts over from the very beginning, then is incremental again.
        lichess.fetch(c, "KnightlyMe", session=s, history_days=0)
        self.assertEqual(s.requests[1][1]["params"]["since"], 0)
        self.assertFalse(lichess.needs_backfill(c, "KnightlyMe", -1))
        lichess.fetch(c, "KnightlyMe", session=s, history_days=0)
        self.assertGreater(s.requests[2][1]["params"]["since"], 0)


class ChesscomTest(unittest.TestCase):
    def test_parse_and_fetch_with_etag(self):
        month = json.loads((FIXTURES / "chesscom_2026_10.json").read_text())
        g = chesscom.parse_game(month["games"][0], "knightlyme")
        self.assertEqual((g.source, g.time_class, g.user_is_white), ("chesscom", "correspondence", False))
        self.assertIsNone(chesscom.parse_game(month["games"][1], "knightlyme"))  # chess960
        c = tmpcache(self)
        arch = {
            "archives": [
                "https://api.chess.com/pub/player/knightlyme/games/2026/09",
                "https://api.chess.com/pub/player/knightlyme/games/2026/10",
            ]
        }
        s = FakeSession(
            [
                ("/games/archives", FakeResponse(200, arch)),
                ("/games/2026/10", [FakeResponse(200, month, {"ETag": 'W/"abc"'}), FakeResponse(304)]),
                ("/games/2026/09", FakeResponse(200, {"games": []})),
            ]
        )
        now = 1793000000  # 2026-10-26: October is the current month
        self.assertEqual(chesscom.fetch(c, "KnightlyMe", session=s, history_days=60, now=now), 2)
        self.assertEqual(chesscom.fetch(c, "KnightlyMe", session=s, history_days=60, now=now), 0)
        oct_reqs = [kw for url, kw in s.requests if url.endswith("2026/10")]
        self.assertEqual(oct_reqs[1]["headers"]["If-None-Match"], 'W/"abc"')
        self.assertEqual(sum(url.endswith("2026/09") for url, _ in s.requests), 1)  # finished month: once

    def test_wider_filters_fetch_every_month_again(self):
        month = json.loads((FIXTURES / "chesscom_2026_10.json").read_text())
        c = tmpcache(self)
        base = "https://api.chess.com/pub/player/knightlyme/games/"
        arch = {"archives": [base + "2019/03", base + "2026/09", base + "2026/10"]}
        s = FakeSession(
            [
                ("/games/archives", FakeResponse(200, arch)),
                ("/games/2026/10", [FakeResponse(200, month, {"ETag": 'W/"abc"'})]),
                ("/games/2026/09", FakeResponse(200, {"games": []})),
            ]
        )
        now = 1793000000  # 2026-10-26: October is the current month
        months = lambda: [(u.rsplit("games/", 1)[1], kw.get("headers")) for u, kw in s.requests if "/games/2" in u]
        self.assertEqual(
            chesscom.fetch(c, "KnightlyMe", session=s, history_days=60, time_classes=["blitz"], now=now), 0
        )
        self.assertTrue(chesscom.needs_backfill(c, "KnightlyMe", 60, ["blitz", "correspondence"], now=now))
        self.assertFalse(chesscom.needs_backfill(c, "KnightlyMe", 60, ["blitz"], now=now))
        c.put_http(base + "2019/03", 'W/"old"', None)  # a month before the look-back, fetched long ago
        s.requests.clear()
        self.assertEqual(chesscom.fetch(c, "KnightlyMe", session=s, history_days=60, time_classes=None, now=now), 2)
        self.assertEqual(c.get_http(base + "2019/03"), (None, None))  # a longer look-back would fetch it again
        self.assertEqual(months(), [("2026/09", {}), ("2026/10", {})])  # September again; no 304 for October
        self.assertFalse(chesscom.needs_backfill(c, "KnightlyMe", 60, None, now=now))

    def test_all_time_backfill(self):
        c = tmpcache(self)
        base = "https://api.chess.com/pub/player/knightlyme/games/"
        arch = {"archives": [base + "2019/03", base + "2026/09", base + "2026/10"]}
        s = FakeSession(
            [
                ("/games/archives", FakeResponse(200, arch)),
                ("/games/", FakeResponse(200, {"games": []})),
            ]
        )
        now = 1793000000  # 2026-10-26
        months = lambda: [u.rsplit("games/", 1)[1] for u, _ in s.requests if "/games/2" in u]
        chesscom.fetch(c, "KnightlyMe", session=s, history_days=30, now=now)
        self.assertEqual(months(), ["2026/09", "2026/10"])
        self.assertFalse(chesscom.needs_backfill(c, "KnightlyMe", 30, now=now))
        self.assertTrue(chesscom.needs_backfill(c, "KnightlyMe", 0, now=now))
        s.requests.clear()
        chesscom.fetch(c, "KnightlyMe", session=s, history_days=0, now=now)
        self.assertEqual(months(), ["2019/03", "2026/10"])  # September is done; October is current
        self.assertFalse(chesscom.needs_backfill(c, "KnightlyMe", 0, now=now))

    def test_cooldown(self):
        c = tmpcache(self)
        self.assertTrue(sources.due(c, "chesscom", "u", now=1000))
        sources.mark_fetched(c, "chesscom", "u", now=1000)
        self.assertFalse(sources.due(c, "chesscom", "u", now=1000 + 3600))
        self.assertTrue(sources.due(c, "chesscom", "u", now=1000 + 3 * 3600))


class SelectTest(unittest.TestCase):
    cfg = Config()

    def g(self, moves, legal=20, current=0, most=None, **cfg):
        """Grade (move, loss, material) triples; returns {move: nag}."""
        c = Config.from_dict(dict(**cfg))
        return {m.move: m.nag for m in grade([Graded(*t) for t in moves], legal, c, current, most)}

    def test_brilliant_and_singular(self):
        # Only one good move; it gives up 3 points that another (bad) line keeps.
        self.assertEqual(self.g([("a", 0, -3), ("b", 30, 0)]), {"a": BRILLIANT, "b": BLUNDER})
        self.assertEqual(self.g([("a", 0, 0), ("b", 30, 0)]), {"a": SINGULAR, "b": BLUNDER})
        self.assertEqual(self.g([("a", 0, -1), ("b", 30, 0)]), {"a": SINGULAR, "b": BLUNDER})  # a pawn isn't enough
        self.assertEqual(self.g([("a", 0, -3)], legal=1), {"a": GOOD})  # forced: nothing to find
        # Winning a piece isn't a sacrifice, even if a (losing) line grabs even more.
        self.assertEqual(
            self.g([("takes_knight", 0, 3), ("takes_queen", 50, 9)]), {"takes_knight": SINGULAR, "takes_queen": BLUNDER}
        )
        # Giving back less than the material you're up still counts against the current balance.
        self.assertEqual(self.g([("a", 0, 2), ("b", 30, 5)], current=5), {"a": BRILLIANT, "b": BLUNDER})

    def test_interesting_and_good(self):
        nags = self.g([("sac", 0, -3), ("safe", 0.8, 0), ("bad", 8, 0)])
        self.assertEqual(nags, {"sac": INTERESTING, "safe": GOOD, "bad": DUBIOUS})
        # Two good moves that sacrifice the same: each is a good sacrifice with another good move beside it.
        self.assertEqual(
            self.g([("x", 0, -3), ("y", 1, -3), ("greedy", 25, 0)]),
            {"x": INTERESTING, "y": INTERESTING, "greedy": BLUNDER},
        )

    def test_most_comes_from_every_legal_move(self):
        # Only the sacrifice was analysed; a move outside the lines keeps the material (`most`), so it is !!.
        self.assertEqual(self.g([("sac", 0, -3)], most=0), {"sac": BRILLIANT})
        # Without that move, nothing keeps more: no sacrifice.
        self.assertEqual(self.g([("sac", 0, -3)], most=-3, current=-3), {"sac": SINGULAR})

    def test_bad_move_bands_and_threshold(self):
        nags = self.g([("best", 0, 0), ("a", 5, 0), ("b", 10, 0), ("c", 10.5, 0), ("d", 20, 0), ("e", 21, 0)])
        self.assertEqual([nags[k] for k in "abcde"], [DUBIOUS, DUBIOUS, MISTAKE, MISTAKE, BLUNDER])
        self.assertEqual(self.g([("best", 0, 0), ("a", 2.9, 0)])["a"], GOOD)  # good_move is 3 by default
        self.assertEqual(self.g([("best", 0, 0), ("a", 3.5, 0)])["a"], NEUTRAL)
        self.assertEqual(self.g([("best", 0, 0), ("a", 4.9, 0)])["a"], NEUTRAL)
        self.assertEqual(self.g([("best", 0, 0), ("a", 3.5, 0)], good_move=4.0)["a"], GOOD)
        self.assertEqual(self.g([("best", 0, 0), ("a", 4, 0)], inaccuracy=3.5)["a"], DUBIOUS)

    def test_forced_mate_needs_a_mating_move(self):
        def g(moves, legal=20):
            return {
                m.move: m.nag
                for m in grade([Graded(mv, loss, 0, mate=mate) for mv, loss, mate in moves], legal, self.cfg)
            }

        # Any forced mate is good, however long; a won position without the mate is not.
        self.assertEqual(
            g([("m3", 0, 3), ("m5", 0, 5), ("won", 0, None), ("worse", 15, None)]),
            {"m3": GOOD, "m5": GOOD, "won": DUBIOUS, "worse": MISTAKE},
        )
        # The only move that keeps the mate is the singular move.
        self.assertEqual(g([("m2", 0, 2), ("won", 0, None)]), {"m2": SINGULAR, "won": DUBIOUS})
        # Being mated isn't a mate to keep: plain WDL grading.
        self.assertEqual(g([("a", 0, -3), ("b", 0, -2)]), {"a": GOOD, "b": GOOD})

    def test_build_card(self):
        card = build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", FakeAnalyser(), self.cfg)
        self.assertEqual(card.played.nag, BLUNDER)
        self.assertEqual([a.move for a in card.alternatives], ["g7g6", "d8e7", "d8f6"])
        self.assertEqual([a.nag for a in card.alternatives], [GOOD, GOOD, GOOD])  # three good moves, no sacrifice
        self.assertIn("g6 was best", card.comment)
        self.assertIn("loses 52% win rate", card.comment)

    def test_build_card_a_small_loss_makes_a_puzzle_under_a_lower_min_loss(self):
        # The played move loses 4 %: not a good move (more than 3 % worse), so a puzzle; no NAG (normal play).
        table = {
            PUZZLE_FEN: Eval(
                20,
                [
                    Line(S(-30, 50, 850, 100), ["g7g6"]),
                    Line(S(-25, 90, 850, 60), ["g8f6"]),
                    Line(S(500, 900, 100, 0), ["a7a6"]),
                ],
            )
        }
        cfg = Config.from_dict({"min_loss": 3})  # the default asks for more than 10
        card = build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", FakeAnalyser(table=table), cfg)
        self.assertEqual((card.played.nag, round(card.loss)), (NEUTRAL, 4))  # the played move may be in the gap
        self.assertIsNone(build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", FakeAnalyser(table=table), self.cfg))

    def test_a_hand_edited_clear_gap(self):
        self.assertEqual(Config.from_dict({"clear_gap": "5"}).select.clear_gap, 5.0)
        self.assertEqual(Config.from_dict({"clear_gap": "10%"}).select.clear_gap, 10.0)

    def test_a_forced_mate_is_always_clear(self):
        from knightly.select import clear

        moves = [Graded("a", 0, 0, mate=2), Graded("b", 7, 0), Graded("c", 50, 0)]
        self.assertTrue(clear(moves, self.cfg))  # b wins the queen but gives up the mate: the mate is the answer
        moves[0].mate = None
        self.assertFalse(clear(moves, self.cfg))
        self.assertTrue(clear(moves, self.cfg, played="b"))  # the played move may be in the gap

    def test_build_card_needs_a_clear_answer(self):
        # d8e7 loses 6 points: neither a good move nor clearly bad (under clear_gap, 10), so no card.
        lines = [
            Line(S(-30, 50, 850, 100), ["g7g6"]),
            Line(S(-10, 110, 850, 40), ["d8e7"]),
            Line(S(500, 900, 100, 0), ["g8f6"]),
        ]
        an = FakeAnalyser(table={PUZZLE_FEN: Eval(20, lines)})
        self.assertIsNone(build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", an, self.cfg))
        card = build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", an, Config.from_dict({"clear_gap": 0}))
        self.assertEqual([a.move for a in card.alternatives][:2], ["g7g6", "d8e7"])
        lines[1] = Line(S(0, 150, 850, 0), ["d8e7"])  # 10.5 points: clearly worse, the answer stands apart
        self.assertIsNotNone(build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", an, self.cfg))

    def test_build_card_a_good_move_is_no_puzzle(self):
        table = {PUZZLE_FEN: Eval(20, [Line(S(-30, 50, 850, 100), ["g7g6"]), Line(S(-29, 55, 850, 95), ["g8f6"])])}
        self.assertIsNone(build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", FakeAnalyser(table=table), self.cfg))

    def test_build_card_min_loss(self):
        table = {
            PUZZLE_FEN: Eval(
                20,
                [
                    Line(S(-30, 50, 850, 100), ["g7g6"]),
                    Line(S(-25, 70, 850, 80), ["g8f6"]),
                    Line(S(500, 900, 100, 0), ["a7a6"]),
                ],
            )
        }
        self.assertIsNone(
            build_card(
                board_at(SCHOLAR_MOVES, 5), 5, "g8f6", FakeAnalyser(table=table), Config.from_dict({"min_loss": 5})
            )
        )
        self.assertEqual(Config.from_dict({"min_loss": 3}).select.min_loss, 3)

    def test_build_punish(self):
        after = board_at(SCHOLAR_MOVES, 6)  # Black's Nf6?? allows Qxf7#
        table = {fen_key(after.fen()): Eval(20, [Line(WHITE_MATES, ["h5f7"]), Line(S(300, 700, 300, 0), ["h5h4"])])}
        card = build_punish(after, 6, "Nf6", FakeAnalyser(table=table), self.cfg)
        self.assertEqual((card.played.move, card.ply, card.fen_key), ("h5f7", 6, fen_key(after.fen())))
        self.assertEqual(card.comment, "Nf6 is punished by Qxf7#.")
        self.assertEqual([a.move for a in card.alternatives], ["h5h4"])
        lines = [Line(WHITE_MATES, ["h5f7"]), Line(S(200, 880, 120, 0), ["h5g4"]), Line(S(300, 700, 300, 0), ["h5h4"])]
        table[fen_key(after.fen())] = Eval(20, lines)  # Qg4 loses 6 points, but the mate is the clear answer
        self.assertIsNotNone(build_punish(after, 6, "Nf6", FakeAnalyser(table=table), self.cfg))
        lines[0] = Line(S(400, 1000, 0, 0), ["h5f7"])  # no mate now: Qg4's 6 points leave the reply unclear
        table[fen_key(after.fen())] = Eval(20, lines)
        self.assertIsNone(build_punish(after, 6, "Nf6", FakeAnalyser(table=table), self.cfg))
        mated = board_at(SCHOLAR_MOVES, 7)
        self.assertIsNone(build_punish(mated, 7, "Qxf7#", FakeAnalyser(), self.cfg))  # the game is over


class GameNagsTest(unittest.TestCase):
    """Grading the moves of a game from a cheap look: the top lines and the played move at the scan depth."""

    def fake(self, table=None):
        an = FakeAnalyser(table=table)
        an.scores = {}  # no eval-bar replay: `cached` then means "searched in full"
        return an

    def test_every_move_is_graded_from_the_cheap_look_not_the_full_search(self):
        from knightly.select import game_nags

        an = self.fake()  # only the position before Nf6?? has lines; elsewhere every move is as good as the next
        nags = game_nags(scholar_game(), an, Config())
        self.assertEqual(nags, {5: BLUNDER})
        self.assertEqual(an.searched, [])  # no full search at all
        self.assertEqual(len(an.topped), 7)  # but every position got the cheap look, so every move can be graded

    def test_an_only_good_move_is_marked_without_a_full_search(self):
        from knightly.select import game_nags

        table = {
            PUZZLE_FEN: Eval(
                10,
                [
                    Line(S(-30, 50, 850, 100), ["g7g6"]),  # the only good move: the second line is 6 points worse
                    Line(S(30, 100, 850, 50), ["d8e7"]),
                    Line(S(40, 110, 850, 40), ["d8f6"]),
                ],
            )
        }
        game = scholar_game(moves=SCHOLAR_MOVES[:5] + ["g7g6"])
        self.assertEqual(game_nags(game, self.fake(table), Config()), {5: SINGULAR})

    def test_a_position_searched_in_full_already_is_graded_from_it(self):
        from knightly.select import game_nags

        an = self.fake()
        an.evaluate(board_at(SCHOLAR_MOVES, 5))  # searched before (e.g. by the pipeline)
        an.topped.clear()
        self.assertEqual(game_nags(scholar_game(), an, Config()), {5: BLUNDER})
        self.assertNotIn(PUZZLE_FEN, an.topped)  # no cheap look needed where the full search is known


class PhasesTest(unittest.TestCase):
    def test_matches_lichess(self):
        for gid, moves, division in division_games():
            self.assertEqual(phases.divide(moves), division, gid)

    def test_phase_at(self):
        self.assertEqual(phases.divide([]), (None, None))
        self.assertEqual(phases.divide(SCHOLAR_MOVES), (None, None))
        self.assertEqual(
            [phases.phase_at((16, 40), p) for p in (0, 15, 16, 39, 40)],
            ["opening", "opening", "middlegame", "middlegame", "endgame"],
        )
        self.assertEqual(phases.phase_at((None, None), 80), "opening")

    def test_endgame_needs_a_middlegame_before_it(self):
        start = chess.Board()
        bare = chess.Board("4k3/pppppppp/8/8/8/8/PPPPPPPP/4K3 w - - 0 1")  # no pieces: both at once
        self.assertEqual(phases.divide_boards([start, bare]), (None, 1))
        self.assertEqual(phases.phase_at((None, 1), 1), "endgame")


AFTER_NF6 = fen_key(board_at(SCHOLAR_MOVES, 6).fen())
# Black's Nf6?? is punished by Qxf7#; the other moves are not.
PUNISH_TABLE = {
    PUZZLE_FEN: __import__("helpers").PUZZLE_EVAL,
    AFTER_NF6: Eval(20, [Line(WHITE_MATES, ["h5f7"]), Line(S(300, 700, 300, 0), ["h5h4"])]),
}


class NotesTest(unittest.TestCase):
    def _note(self, notes_text="Opening"):
        g = scholar_game()
        an = FakeAnalyser(table=PUNISH_TABLE)
        first = build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", an, Config())
        second = build_punish(board_at(SCHOLAR_MOVES, 6), 6, "Nf6", an, Config())
        return notes.build_puzzle(g, SCHOLAR_SCORES, first, second, notes_text)

    def test_golden_pgn(self):
        """The card UI's tests parse this file too (card/test/generated.test.ts)."""
        n = self._note()
        if os.environ.get("UPDATE_GOLDEN"):
            GOLDEN.write_text(n.pgn + "\n")
        self.assertEqual(n.pgn + "\n", GOLDEN.read_text())
        self.assertEqual(n.cards, "{{c1::1::1}} {{c2::2::2}}")
        self.assertEqual(n.key, puzzles.puzzle_key(PUZZLE_FEN, 5))
        self.assertEqual(n.new_cards, 2)
        # The tags describe the first puzzle only.
        self.assertEqual(
            n.tags,
            [
                "knightly",
                notes.note_key_tag(n.key),
                "knightly::color::black",
                "knightly::motif::other",
                "knightly::opening::king-s-pawn-game",
                "knightly::phase::opening",
                "knightly::rated",
                "knightly::result::loss",
                "knightly::severity::blunder",
                "knightly::site::lichess",
                "knightly::time::blitz",
            ],
        )
        self.assertNotIn("#0", n.pgn)
        self.assertNotIn("100.00", n.pgn)

    def test_two_puzzles_one_note(self):
        n = self._note()
        self.assertEqual(n.card_ids, {PUZZLE_FEN: 1, AFTER_NF6: 2})
        self.assertEqual(notes.card_ids(n.pgn), {PUZZLE_FEN: 1, AFTER_NF6: 2})
        self.assertEqual(n.pgn.count("[Event"), 1)  # one game: the punishment follows the mistake

    def test_one_puzzle_when_nothing_to_punish(self):
        first = build_card(board_at(SCHOLAR_MOVES, 5), 5, "g8f6", FakeAnalyser(table=PUNISH_TABLE), Config())
        n = notes.build_puzzle(scholar_game(), SCHOLAR_SCORES, first, None, "")
        self.assertEqual((n.cards, n.new_cards), ("{{c1::1::1}}", 1))

    def test_opponent_card_comment_and_tag(self):
        table = {
            fen_key(board_at(SCHOLAR_MOVES, 2).fen()): Eval(
                20, [Line(S(30, 100, 850, 50), ["g1f3", "b8c6"]), Line(S(-200, 0, 600, 400), ["d1h5", "b8c6"])]
            )
        }
        card = build_card(board_at(SCHOLAR_MOVES, 2), 2, "d1h5", FakeAnalyser(table=table), Config(), "Opponent")
        self.assertFalse(card.mine)
        self.assertTrue(card.comment.startswith("Opponent played Qh5 here, losing 22% win rate."))
        self.assertIn("knightly::opponent", notes.build_puzzle(scholar_game(), SCHOLAR_SCORES, card, None, "").tags)

    def test_key_and_tag_roundtrip(self):
        key = puzzles.puzzle_key(PUZZLE_FEN, 5)
        tag = notes.note_key_tag(key)
        self.assertTrue(tag.startswith("knightly::puzzle::005-"))
        self.assertEqual(notes.key_from_tags(["x", tag]), key)
        self.assertIsNone(notes.key_from_tags(["knightly", "knightly::game::lichess-1::opening"]))
        self.assertEqual(puzzles.parse_key(key)[0], 5)
        self.assertIsNone(puzzles.parse_key("lichess:abcd:opening"))

    def test_notes_field(self):
        text = notes.puzzle_notes(
            "Opening", ['<div class="kr-stats" data-card="1">x</div>', ""], ["Bd3 would also be a good move if x."]
        )
        self.assertEqual(
            text,
            'Opening<br><div class="kr-stats" data-card="1">x</div><br><b>Similar positions</b>'
            "<br>Bd3 would also be a good move if x.",
        )
        self.assertEqual(notes.puzzle_notes("Opening", [], []), "Opening")

    def test_field_roundtrip(self):
        pgn = self._note().pgn
        self.assertEqual(notes.field_to_pgn(notes.pgn_to_field(pgn)), pgn)


class OpeningsTest(unittest.TestCase):
    def test_classify_and_family(self):
        eco, name = openings.classify(SICILIAN)
        self.assertEqual((eco, name), ("B90", "Sicilian Defense: Najdorf Variation"))
        self.assertEqual(openings.family(name), "Sicilian Defense")
        # A transposition (1. Nf3 c5 2. e4) still lands in the table.
        self.assertEqual(openings.classify(["g1f3", "c7c5", "e2e4"])[1], "Sicilian Defense")
        self.assertEqual(openings.classify([]), ("", "Other"))


def seed(test, games, user="knightlyme"):
    c = tmpcache(test)
    c.put_games(games, user)
    return c


def recent(**kw):
    import time as _t

    kw.setdefault("end_ts", int(_t.time()) - 3600)
    return scholar_game(**kw)


# No per-game quotas, unless a test sets them.
NO_QUOTAS = {
    "max_puzzles_per_game": -1,
    "max_opening_puzzles": -1,
    "max_middlegame_puzzles": -1,
    "max_endgame_puzzles": -1,
}
CFG = {"lichess_user": "KnightlyMe", "stockfish_path": "x", **NO_QUOTAS}
# A second position like the scholar's (the bishop on b5 instead of c4), where Nf6 is also a mistake.
B_MOVES = ["e2e4", "e7e5", "d1h5", "b8c6", "f1b5", "g8f6"]
B_TABLE = {
    fen_key(board_at(B_MOVES, 5).fen()): Eval(
        20,
        [
            Line(S(-30, 50, 850, 100), ["g7g6", "h5f3"]),
            Line(S(-20, 55, 850, 95), ["d8e7", "b1c3"]),
            Line(S(-10, 60, 850, 90), ["d8f6", "b1c3"]),
            Line(S(400, 800, 200, 0), ["g8f6", "h5f7"]),
        ],
    )
}


def _ev(*lines, depth=20):
    """An Eval from (uci, score) pairs, best first."""
    return Eval(depth, [Line(sc, [mv]) for mv, sc in lines])


def _mate(n):
    """White's view: White mates in n (n > 0), or is mated in -n."""
    return Score(mate=n, wdl=(1000, 0, 0) if n > 0 else (0, 0, 1000))


class ScriptedStockfish:
    """A Stockfish process scripted per position (for `Analyser`, through its pool): the values are the side to
    move's win/draw/loss, as UCI reports them. The table is White's view, as `Line.score` is. Moves the table does
    not name are losing. The search itself (multipv, searchmoves, depth) is the real code's."""

    def __init__(self, table):
        from knightly.cache import fen_key as _fen_key

        self.table, self.calls, self.streams, self._fen_key = table, [], [], _fen_key

    def analysis(self, board, limit, multipv, root_moves=None):
        from helpers import FakeAnalysis

        self.calls.append((multipv, [m.uci() for m in root_moves] if root_moves else None))
        ev = self.table.get(self._fen_key(board.fen()))
        vals = {m.uci(): (0, 0, 1000) for m in board.legal_moves}
        if ev:
            for l in ev.lines:
                if l.moves:
                    w, d, lo = l.score.wdl
                    vals[l.moves[0]] = (w, d, lo) if board.turn == chess.WHITE else (lo, d, w)
        moves = [m.uci() for m in (root_moves or board.legal_moves)]
        ranked = sorted(moves, key=lambda m: -(vals[m][0] + vals[m][1] / 2))[:multipv]
        infos = [
            {
                "depth": depth,
                "multipv": k,
                "nodes": 1000 * depth,
                "nps": 500000,
                "time": 0.01 * depth,
                "pv": [chess.Move.from_uci(m)],
                "score": chess.engine.PovScore(chess.engine.Cp(0), board.turn),
                "wdl": chess.engine.PovWdl(chess.engine.Wdl(*vals[m]), board.turn),
            }
            for depth in range(1, (limit.depth or 13) + 1)
            for k, m in enumerate(ranked, start=1)
        ]
        return FakeAnalysis(infos)


class FollowTest(unittest.TestCase):
    """Solution trees (follow.py): White solves from the start position."""

    def card(self, alternatives, mate=False):
        from knightly.model import CardSpec, Choice

        return CardSpec(
            fen_key=fen_key(chess.STARTING_FEN),
            ply=0,
            played=Choice("a2a3", MISTAKE, S(0, 0, 1000, 0)),
            alternatives=[Choice(m, GOOD, S(0, 0, 1000, 0)) for m in alternatives],
            loss=10,
            mate=mate,
        )

    def tree(self, table, alternatives=("e2e4",), mate=False, solver=chess.WHITE, board=None, **kw):
        from knightly import follow

        card = self.card(alternatives, mate)
        an = FakeAnalyser(table=table)
        follow.follow_puzzle(
            board or chess.Board(), card, an, Config(), solver=solver, seen=kw.pop("seen", set()), **kw
        )
        return card, an

    @staticmethod
    def key(*moves):
        return fen_key(board_at(list(moves), len(moves)).fen())

    @staticmethod
    def moves(ch):
        return [(c.move, c.nag) for c in ch.children]

    def test_the_defender_branches_on_good_replies_and_the_solver_on_a_big_gap(self):
        e4, e4e5, e4c5 = self.key("e2e4"), self.key("e2e4", "e7e5"), self.key("e2e4", "c7c5")
        table = {
            e4: _ev(
                ("e7e5", score_for(48)), ("c7c5", score_for(48.5)), ("d7d6", score_for(51))
            ),  # Black's view: 52, 51.5, 49
            e4e5: _ev(("g1f3", score_for(52)), ("b1c3", score_for(51.5)), ("f1c4", score_for(46))),  # gap 6: follow
            e4c5: _ev(("g1f3", score_for(52)), ("d2d4", score_for(51.6)), ("c2c3", score_for(48.5))),  # gap 3.5: stop
        }
        card, _ = self.tree(table)
        e4node = card.alternatives[0]
        self.assertEqual([c.move for c in e4node.children], ["e7e5", "c7c5"])  # d6 is 3 % worse: not a good reply
        e5, c5 = e4node.children
        self.assertEqual([c.move for c in e5.children], ["g1f3", "b1c3", "f1c4"])  # all moves of the solver, graded
        self.assertEqual([c.nag for c in e5.children], [GOOD, GOOD, DUBIOUS])
        self.assertEqual(c5.children, [])  # the gap to the best other move is under 5 %: the line ends

    def test_the_full_search_runs_only_where_the_solvers_line_goes_on(self):
        from knightly import follow

        e4, e4e5, e4c5 = self.key("e2e4"), self.key("e2e4", "e7e5"), self.key("e2e4", "c7c5")
        table = {
            e4: _ev(("e7e5", score_for(48)), ("c7c5", score_for(48.5)), ("d7d6", score_for(51))),
            e4e5: _ev(("g1f3", score_for(52)), ("b1c3", score_for(51.5)), ("f1c4", score_for(46))),  # gap 6: a card
            e4c5: _ev(("g1f3", score_for(52)), ("d2d4", score_for(51.6)), ("c2c3", score_for(48.5))),  # gap 3.5
        }
        _, an = self.tree(table)
        self.assertEqual(an.searched, [e4e5])  # the defender's replies and the ended line come from probes
        self.assertLessEqual({e4, e4e5, e4c5}, set(an.probed))  # (and the positions below e5's moves: no lines)
        dynamic = follow.DYNAMIC
        follow.DYNAMIC = False
        self.addCleanup(setattr, follow, "DYNAMIC", dynamic)
        _, an = self.tree(table)
        self.assertLessEqual({e4, e4e5, e4c5}, set(an.searched))
        self.assertEqual(an.probed, [])

    def test_a_side_that_may_win_whatever_it_plays_gets_the_full_search(self):
        e4 = self.key("e2e4")
        table = {e4: _ev(("e7e5", score_for(20)), ("c7c5", score_for(24)))}  # Black's best wins most games
        _, an = self.tree(table)
        self.assertEqual(an.searched, [e4])  # `decided` True needs every move

    def test_a_drawish_position_ends_the_line_on_either_side(self):
        e4, e4e5 = self.key("e2e4"), self.key("e2e4", "e7e5")
        drawn = lambda w, l: S(0, w, 1000 - w - l, l)
        table = {  # the defender's position draws 94 % of the games: its replies are not followed
            e4: _ev(("e7e5", drawn(30, 30)), ("c7c5", drawn(25, 35)), ("d7d6", drawn(20, 40))),
        }
        card, an = self.tree(table)
        node = card.alternatives[0]
        self.assertEqual((node.children, node.comment), ([], "A draw with best play."))
        table = {  # the solver's position: a gap of 6 would make it a decision, but it draws 90 % of the games
            e4: _ev(("e7e5", score_for(48)), ("c7c5", score_for(55))),
            e4e5: _ev(("g1f3", drawn(70, 30)), ("f1c4", drawn(10, 90))),
        }
        card, an = self.tree(table)
        e5 = card.alternatives[0].children[0]
        self.assertEqual((e5.move, e5.children, e5.comment), ("e7e5", [], "A draw with best play."))
        self.assertNotIn(e4e5, an.searched)  # no card there: the full search never runs

    def test_decided_games_end_with_a_comment(self):
        e4 = self.key("e2e4")
        table = {e4: _ev(("e7e5", score_for(20)), ("c7c5", score_for(24)))}  # Black wins most games after either move
        card, _ = self.tree(table)
        node = card.alternatives[0]
        self.assertEqual((node.children, node.comment), ([], "The game is decided: Black is winning."))

    def test_a_stockfish_mate_ends_a_line_that_is_not_a_mate_puzzle(self):
        table = {self.key("e2e4"): _ev(("e7e5", _mate(3)), ("c7c5", _mate(3)))}
        card, _ = self.tree(table)
        self.assertEqual(card.alternatives[0].comment, "Mate in 3 according to Stockfish.")
        self.assertEqual(card.alternatives[0].children, [])

    def test_a_mate_puzzle_keeps_the_shortest_mate_and_the_longest_resistance(self):
        e4, e4e5, e4c5 = self.key("e2e4"), self.key("e2e4", "e7e5"), self.key("e2e4", "c7c5")
        table = {
            e4: _ev(("e7e5", _mate(3)), ("c7c5", _mate(3)), ("d7d6", _mate(2))),  # Black is mated in 3, 3 or 2
            e4e5: _ev(("g1f3", _mate(2)), ("b1c3", _mate(2)), ("f1c4", _mate(4))),  # a slower mate exists too: stop
            e4c5: _ev(("g1f3", _mate(2)), ("f1c4", score_for(70))),  # the next best is no mate: follow
        }
        card, _ = self.tree(table, mate=True)
        e5, c5 = card.alternatives[0].children
        self.assertEqual([c.move for c in card.alternatives[0].children], ["e7e5", "c7c5"])  # not d6 (mate in 2)
        self.assertEqual(e5.children, [])
        self.assertEqual([c.move for c in c5.children], ["g1f3", "f1c4"])

    def test_the_solver_being_mated_ends_the_line(self):
        e4 = self.key("e2e4")
        table = {
            e4: _ev(("e7e5", score_for(50)), ("c7c5", score_for(55))),
            self.key("e2e4", "e7e5"): _ev(("g1f3", _mate(-2)), ("b1c3", _mate(-2))),
        }  # White is mated either way
        card, _ = self.tree(table, mate=True)
        self.assertEqual(card.alternatives[0].children[0].children, [])

    def test_a_solver_position_the_card_asks_about_has_every_legal_move(self):
        """Regression: a probe that stops early at a solver's position must not leave a position the card asks about
        with some of its legal moves. The note keeps one reply below each alternative (`trimmed(c, 1)`, build.py),
        so that position is a leaf and the card ends there as solved. On this branch the stop writes no move at all
        (`_look` returns None), so there is nothing partial to expose; this test only holds while that stays so."""
        from knightly.follow import trimmed

        e4, e4e5 = self.key("e2e4"), self.key("e2e4", "e7e5")
        table = {
            e4: _ev(("e7e5", score_for(48)), ("c7c5", score_for(48.5))),
            e4e5: _ev(
                ("g1f3", score_for(52)), ("b1c3", score_for(51.8)), ("f1c4", score_for(51.6)), ("d2d4", score_for(51.5))
            ),  # the solver's line ends here (gap under 5 %): the probe's moves are not written on this branch
        }
        card, _ = self.tree(table)
        e5 = next(c for c in card.alternatives[0].children if c.move == "e7e5")
        self.assertLess(len(e5.children), 29)  # sanity: the untrimmed stop writes fewer than the 29 legal moves

        def check(node, board, solver):
            after = board.copy()
            after.push(chess.Move.from_uci(node.move))
            if after.turn == solver and node.children:  # the card asks the user about this position
                legal = {m.uci() for m in after.legal_moves}
                self.assertEqual({c.move for c in node.children}, legal, after.fen())
            for c in node.children:
                check(c, after, solver)

        board = chess.Board()
        for alt in (trimmed(c, 1) for c in card.alternatives):
            check(alt, board, chess.WHITE)

    def test_the_real_probe_and_tree_never_ask_about_a_position_with_some_legal_moves(self):
        """Regression through the real algorithms: the real `Analyser` (the real full search, probe, stop rule and
        cache) drives `follow_puzzle`; only the Stockfish process is scripted. At every solver position with replies
        written under it, every legal move must be there: that is where the card asks the user to answer. e4c5 is a
        probe stop (the gap to the first other move is under GAP). A version that writes the probe's moves there
        writes 4 of its 30 legal moves, and this test fails."""
        import tempfile
        from pathlib import Path

        from knightly import follow
        from knightly.cache import SqliteCache
        from knightly.engine.analyse import Analyser
        from knightly.engine.broker import Pool

        e4, e4e5, e4c5 = self.key("e2e4"), self.key("e2e4", "e7e5"), self.key("e2e4", "c7c5")
        table = {
            e4: _ev(("e7e5", score_for(48)), ("c7c5", score_for(48.5)), ("d7d6", score_for(51))),
            e4e5: _ev(("g1f3", score_for(52)), ("b1c3", score_for(51.5)), ("f1c4", score_for(46))),  # gap 6: a card
            e4c5: _ev(("g1f3", score_for(52)), ("d2d4", score_for(51.6)), ("c2c3", score_for(48.5))),  # gap 3.5: stop
        }
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cache = SqliteCache(Path(tmp.name) / "c.sqlite")
        self.addCleanup(cache.close)
        cfg = Config()
        proc = ScriptedStockfish(table)
        pool = Pool(cfg)
        pool.inject(proc)
        card = self.card(("e2e4",))
        follow.follow_puzzle(chess.Board(), card, Analyser(cfg, cache, pool=pool), cfg, solver=chess.WHITE, seen=set())
        self.assertTrue(any(m is not None for _, m in proc.calls))  # the probe ran (not only full searches)
        checked = 0

        def check(node, board):
            nonlocal checked
            after = board.copy()
            after.push(chess.Move.from_uci(node.move))
            if after.turn == chess.WHITE and node.children:  # the card asks the solver to answer here
                checked += 1
                legal = {m.uci() for m in after.legal_moves}
                self.assertEqual({c.move for c in node.children}, legal, after.fen())
            for c in node.children:
                check(c, after)

        for alt in card.alternatives:
            check(alt, chess.Board())
        self.assertGreater(checked, 0)  # not vacuous: the decision after e7e5 was checked

    def test_a_transposition_is_written_once(self):
        a = self.key("e2e4", "e7e5", "d2d4")
        table = {
            self.key("e2e4"): _ev(("e7e5", score_for(48)), ("d7d6", score_for(60))),
            self.key("e2e4", "e7e5"): _ev(("d2d4", score_for(53)), ("g1f3", score_for(46))),  # gap 7
            self.key("d2d4"): _ev(("e7e5", score_for(48)), ("d7d6", score_for(60))),
            self.key("d2d4", "e7e5"): _ev(("e2e4", score_for(53)), ("g1f3", score_for(46))),
            a: _ev(("e5d4", score_for(48)), ("d7d6", score_for(60))),
        }
        card, _ = self.tree(table, alternatives=("e2e4", "d2d4"), seen={fen_key(chess.STARTING_FEN)})
        first = card.alternatives[0].children[0].children[0]  # e4 e5 d4: written in full
        second = card.alternatives[1].children[0].children[0]  # d4 e5 e4: the same position
        self.assertEqual((first.move, second.move), ("d2d4", "e2e4"))
        self.assertTrue(first.children)
        self.assertEqual((second.children, second.comment), ([], "Transposes to a line above."))

    def test_draw_rules(self):
        from knightly.follow import draw_reason

        b = chess.Board()
        for m in ["g1f3", "g8f6", "f3g1", "f6g8"] * 2:
            b.push_uci(m)
        self.assertEqual(draw_reason(b), "Draw by threefold repetition.")
        self.assertEqual(draw_reason(chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 100 80")), "Draw by the fifty-move rule.")
        self.assertEqual(draw_reason(chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")), "Draw: not enough material.")
        self.assertEqual(draw_reason(chess.Board()), "")

    def test_a_tree_out_of_time_searches_nothing_more(self):  # #116
        e4, e4e5, e4c5 = self.key("e2e4"), self.key("e2e4", "e7e5"), self.key("e2e4", "c7c5")
        table = {
            e4: _ev(("e7e5", score_for(48)), ("c7c5", score_for(48.5)), ("d7d6", score_for(51))),
            e4e5: _ev(("g1f3", score_for(52)), ("b1c3", score_for(51.5)), ("f1c4", score_for(46))),
            e4c5: _ev(("g1f3", score_for(52)), ("d2d4", score_for(51.6)), ("c2c3", score_for(48.5))),
        }
        card, an = self.tree(table, stop=lambda: True)
        self.assertEqual(card.alternatives[0].children, [])  # not even the first reply's lines
        self.assertEqual((an.searched, an.probed), ([], []))

    def test_a_tree_at_its_size_cap_keeps_the_positions_it_has(self):  # #116
        from knightly import follow

        e4, e4e5 = self.key("e2e4"), self.key("e2e4", "e7e5")
        table = {
            e4: _ev(("e7e5", score_for(48)), ("c7c5", score_for(48.5)), ("d7d6", score_for(51))),
            e4e5: _ev(("g1f3", score_for(52)), ("b1c3", score_for(51.5)), ("f1c4", score_for(46))),
        }
        state = follow.TreeState(max_nodes=1)
        card, an = self.tree(table, state=state)
        e4node = card.alternatives[0]
        self.assertEqual([c.move for c in e4node.children], ["e7e5", "c7c5"])  # the first position is kept
        self.assertEqual(e4node.children[0].children, [])  # the position after it is past the cap
        self.assertIn(follow.CUT_TEXT, e4node.children[0].comment)  # and the line says so
        self.assertEqual((state.nodes, state.cut), (1, True))
        self.assertEqual(an.searched, [])

    def test_a_drawn_line_is_not_followed(self):
        b = chess.Board()
        for m in ["g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1"]:
            b.push_uci(m)
        card, _ = self.tree({}, alternatives=("f6g8",), solver=chess.BLACK, board=b)
        self.assertEqual(card.alternatives[0].comment, "Draw by threefold repetition.")

    def test_decided_positions_make_no_puzzle(self):
        from knightly.select import decided

        b = board_at(SCHOLAR_MOVES, 5)
        lines = lambda *pcts: {m: Line(score_for(100 - p), [m]) for m, p in zip(["g7g6", "d8e7", "d8f6"], pcts)}
        self.assertTrue(decided(b, lines(90, 80, 76)))  # Black wins whatever it plays
        self.assertFalse(decided(b, lines(24, 20, 10)))  # loses whatever it plays
        self.assertIsNone(decided(b, lines(90, 80, 70)))  # one move wins only 40 % of the time
        self.assertIsNone(decided(b, lines(30, 20, 10)))
        self.assertIsNone(decided(b, {"g8f6": Line(WHITE_MATES, ["g8f6"]), "g7g6": Line(score_for(40), ["g7g6"])}))
        table = {PUZZLE_FEN: Eval(20, [Line(S(-500, 0, 200, 800), ["g7g6"]), Line(S(-300, 0, 450, 550), ["g8f6"])])}
        self.assertIsNone(build_card(b, 5, "g8f6", FakeAnalyser(table=table), Config()))  # Black wins either way

    def test_a_drawish_position_is_not_decided(self):
        from knightly.select import decided

        lines = {m: Line(S(29, 56, 938, 6), [m]) for m in ["e7e5", "c7c5"]}  # Black scores 47.5 % after 1. e4
        board = chess.Board()
        board.push_uci("e2e4")
        self.assertIsNone(decided(board, lines))

    def test_a_decided_punishment_makes_no_second_card(self):
        after = board_at(SCHOLAR_MOVES, 6)
        table = {fen_key(after.fen()): _ev(("h5h4", score_for(80)), ("h5g4", score_for(76)))}  # White wins whatever
        self.assertIsNone(build_punish(after, 6, "Nf6", FakeAnalyser(table=table), Config()))


class ProgressTest(unittest.TestCase):
    def test_plan_and_advance_count_like_a_queue(self):
        t = Tracker()
        t.stage("analyse", "Ply 0", total=3, unit="moves", step="depth 5 of 13")
        t.plan(2)
        threads = [threading.Thread(target=lambda: [t.advance() for _ in range(50)]) for _ in range(4)]
        [th.start() for th in threads]
        [th.join() for th in threads]
        s = t.snapshot()
        self.assertEqual((s.done, s.total, s.unit, s.step), (200, 5, "moves", "depth 5 of 13"))

    def test_stage_changes_are_forced_and_advances_throttled(self):
        now = [0.0]
        t = Tracker(clock=lambda: now[0], min_interval=1.0)
        seen = []
        t.listen(lambda s: seen.append((s.stage, s.done)))
        t.stage("analyse", "a", total=10)
        for _ in range(5):
            t.advance()  # within the interval: not delivered
        self.assertEqual(seen, [("analyse", 0)])
        now[0] = 2.0
        t.advance()
        t.stage("analyse", "b", total=4)  # forced even right after
        self.assertEqual(seen, [("analyse", 0), ("analyse", 6), ("analyse", 0)])

    def test_rate_and_eta(self):
        now = [0.0]
        t = Tracker(clock=lambda: now[0])
        t.stage("analyse", "x", total=100)
        for i in range(1, 11):
            now[0] = i * 0.5
            t.advance()
        s = t.snapshot()
        self.assertAlmostEqual(s.rate, 2.0, places=1)
        self.assertAlmostEqual(s.eta, 45.0, places=0)
        d = progress.describe(s)
        self.assertIn("10 of 100", d["stage"])
        self.assertIn("2.0/s", d["stage"])
        self.assertAlmostEqual(d["stage_ratio"], 0.1)

    def test_sub_stage_restores_the_outer_one(self):
        t = Tracker()
        t.stage("analyse", "outer", total=10, unit="moves")
        t.advance(4)
        with t.sub("cards", "grading", total=7, unit="positions"):
            t.advance()
            self.assertEqual((t.snapshot().stage, t.snapshot().done, t.snapshot().total), ("cards", 1, 7))
        s = t.snapshot()
        self.assertEqual((s.stage, s.message, s.done, s.total), ("analyse", "outer", 4, 10))

    def test_engine_rows(self):
        t = Tracker()
        t.engine("stockfish", "Stockfish 17", True)
        t.search_start("stockfish", chess.STARTING_FEN, 0, 20, 13)
        t.search_progress("stockfish", depth=9, nodes=10**6, nps=1_200_000, ms=800)
        d = progress.describe(t.snapshot())["engines"]
        self.assertEqual(d["stockfish"]["detail"], "ply 0 · depth 9 of 13 · 20 lines · 1200 knps")
        self.assertAlmostEqual(d["stockfish"]["ratio"], 9 / 13)
        t.search_end("stockfish", ms=900)
        t.search_end("stockfish", cached=True)
        self.assertEqual(
            progress.describe(t.snapshot())["engines"]["stockfish"]["counts"], "1 searched · 1 from the cache"
        )
        self.assertEqual(progress.describe(t.snapshot())["engines"]["stockfish"]["detail"], "idle")

    def test_legacy_listener(self):
        calls = []
        t = Tracker()
        t.listen(progress.legacy_listener(lambda *a: calls.append(a)))
        t.found(0, 3)
        t.stage("analyse", "Ply 0 (0 of 3 puzzles found)", total=4, unit="moves", step="depth 5 of 13")
        self.assertEqual(
            calls, [("analyse", 0, 3, "Ply 0 (0 of 3 puzzles found)"), ("positions", 0, 4, "depth 5 of 13")]
        )

    def test_engine_streams_progress_and_caches_like_analyse(self):
        from knightly.engine.analyse import Engine

        t = Tracker()
        t.engine("stockfish", "SF", True)
        seen = []

        class Proc:
            def analysis(self, board, limit, multipv, root_moves=None):
                return FakeAnalysis(
                    [sf_info(5), sf_info(9), sf_info(13)],
                    on_info=lambda i: seen.append(t.snapshot().engines["stockfish"].depth),
                )

        c = tmpcache(self)
        eng = Engine(Config.from_dict({"sf_depth": 13}), c, tracker=t)
        eng.pool.inject(Proc())
        b = chess.Board()
        ev = eng.evaluate(b)
        self.assertEqual(seen, [0, 5, 9])  # the depth shown while each info arrives (the last one is current after)
        self.assertEqual(t.snapshot().engines["stockfish"].depth, 13)
        self.assertEqual(ev.lines[0].moves, ["e2e4"])
        e = t.snapshot().engines["stockfish"]
        self.assertEqual((e.searches, e.cached, e.busy), (1, 0, False))
        eng.evaluate(b)  # from the cache
        e = t.snapshot().engines["stockfish"]
        self.assertEqual((e.searches, e.cached), (1, 1))

    def test_cancel_stops_a_search_in_progress(self):
        from knightly.engine.analyse import Engine

        cancel = threading.Event()
        made = []

        class Proc:
            def analysis(self, board, limit, multipv, root_moves=None):
                a = FakeAnalysis(
                    [sf_info(5), sf_info(9), sf_info(13)], on_info=lambda i: cancel.set() if i["depth"] == 9 else None
                )
                made.append(a)
                return a

        eng = Engine(Config.from_dict({"sf_depth": 13}), tmpcache(self), cancel=cancel)
        eng.pool.inject(Proc())
        with self.assertRaises(http.Cancelled):
            eng.evaluate(chess.Board())
        self.assertTrue(made[0].stopped)


class SubNoteTest(unittest.TestCase):
    """A decision position inside a mistake's tree is a note of its own, made before the mistake's (leaf to root)."""

    def pos(self, *moves):
        b = board_at(SCHOLAR_MOVES, 5)
        for m in moves:
            b.push_uci(m)
        return b

    def table(self):
        e = fen_key(self.pos("d8e7").fen())  # after 3... Qe7: White to move (the opponent)
        x1 = fen_key(self.pos("d8e7", "b1c3").fen())  # Black's decision: g6 and h6 are good, b6 loses 8 %
        x2 = fen_key(self.pos("d8e7", "d2d3").fen())  # a small gap: the line ends there
        q = fen_key(self.pos("d8e7", "b1c3", "b7b6").fen())  # after the mistake b6: White punishes
        qxf7 = fen_key(self.pos("d8e7", "b1c3", "b7b6", "h5f7").fen())
        return {
            **PUNISH_TABLE,
            e: _ev(("b1c3", score_for(51)), ("d2d3", score_for(50.5)), ("a2a3", score_for(40))),
            x1: _ev(("g7g6", score_for(48)), ("h7h6", score_for(48.5)), ("b7b6", score_for(56))),
            x2: _ev(("g7g6", score_for(48)), ("b7b6", score_for(50))),
            q: _ev(("h5f7", score_for(70)), ("g1f3", score_for(69.5)), ("a2a3", score_for(40))),
            qxf7: _ev(("e7f7", score_for(50)), ("e8d8", score_for(70))),
        }

    def go(self, games=None, existing=None, **kw):
        c = seed(self, games or [recent()])
        table = self.table()
        kw.setdefault("clear_gap", 0)  # b6 loses 8 %: these tests are about the tree, not about clear answers
        return c, update.run(
            Config.from_dict(dict(**CFG, **kw)),
            c,
            fetch=False,
            existing=existing or {},
            analyser_factory=lambda *a: FakeAnalyser(table=table),
        )

    def test_no_tree_when_the_cards_play_out(self):
        # solution_trees off (#87's play-out): the mistake's note only, its two cards, no tree note, no replies.
        _, res = self.go(solution_trees=False)
        self.assertEqual([(n.key, n.new_cards) for n in res.notes], [(puzzles.puzzle_key(PUZZLE_FEN, 5), 2)])
        game = chess.pgn.read_game(io.StringIO(res.notes[0].pgn))
        first = next(n for n in game.mainline() if "[%kr 1]" in n.comment)
        others = [a for a in first.parent.variations if a is not first]
        self.assertTrue(others)
        for answer in others:  # the moves of card 1: the punishment line goes on, the others stop
            self.assertEqual(answer.variations, [], answer.san())
        # the punishment's play-out length (#87): where its main line settles, plus 2, at least 3
        second = next(n for n in first.mainline() if "[%kr 2]" in n.comment)
        self.assertIn("[%krt 3]", second.comment)

    def test_a_note_made_without_trees_gets_them_back(self):
        c, res = self.go(solution_trees=False)
        (note,) = res.notes
        self.assertFalse(puzzles.Store(c).get(note.key).trees)
        again = update.run(
            Config.from_dict(dict(**CFG, clear_gap=0)),
            c,
            fetch=False,
            existing={note.key: note.pgn},
            analyser_factory=lambda *a: FakeAnalyser(table=self.table()),
        )
        keys = [n.key for n in again.notes]
        self.assertIn(note.key, keys)  # rebuilt in place, now with its replies
        self.assertEqual(len(keys), 2)  # and the tree's note
        self.assertFalse(puzzles.Store(c).get(note.key).trees)  # until a run sees the new note in the collection
        rebuilt = {n.key: n.pgn for n in again.notes}
        update.run(
            Config.from_dict(dict(**CFG, clear_gap=0)),
            c,
            fetch=False,
            existing=rebuilt,
            analyser_factory=lambda *a: FakeAnalyser(table=self.table()),
        )
        self.assertTrue(puzzles.Store(c).get(note.key).trees)

    def test_a_cut_tree_is_finished_by_a_later_run(self):  # #116
        import threading

        c = seed(self, [recent()])
        cfg = Config.from_dict(dict(**CFG, clear_gap=0))

        def cancelled(*a):
            an = FakeAnalyser(table=self.table())
            an.cancel = threading.Event()
            an.cancel.set()  # every tree is cut before its first position
            return an

        first = update.run(cfg, c, fetch=False, existing={}, analyser_factory=cancelled)
        (note,) = first.notes
        self.assertFalse(puzzles.Store(c).get(note.key).trees)  # not complete: a later run rebuilds it
        self.assertIn("Not analysed further", note.pgn)
        again = update.run(
            cfg,
            c,
            fetch=False,
            existing={note.key: note.pgn},
            analyser_factory=lambda *a: FakeAnalyser(table=self.table()),
        )
        self.assertEqual(len(again.notes), 2)  # the mistake's note, rebuilt with its tree and the tree's note

    def test_a_tree_cut_by_the_size_cap_is_final(self):  # #116
        from unittest import mock

        from knightly import follow

        c = seed(self, [recent()])
        cfg = Config.from_dict(dict(**CFG, clear_gap=0))
        with mock.patch.object(follow, "TREE_MAX_POSITIONS", 1):
            first = update.run(
                cfg,
                c,
                fetch=False,
                existing={},
                analyser_factory=lambda *a: FakeAnalyser(table=self.table()),
            )
        (note,) = first.notes
        self.assertIn("Not analysed further", note.pgn)
        self.assertTrue(puzzles.Store(c).get(note.key).trees)  # the cap would cut it again: not rebuilt
        again = update.run(
            cfg,
            c,
            fetch=False,
            existing={note.key: note.pgn},
            analyser_factory=lambda *a: FakeAnalyser(table=self.table()),
        )
        self.assertEqual(again.notes, [])

    def test_a_note_waiting_for_its_trees_is_not_outdated(self):
        c, res = self.go(solution_trees=False)
        (note,) = res.notes
        again = update.run(
            Config.from_dict(dict(**CFG, clear_gap=0, update_notes=False, suspend_outdated=True)),
            c,
            fetch=False,
            existing={note.key: note.pgn},
            analyser_factory=lambda *a: FakeAnalyser(table=self.table()),
        )
        self.assertNotIn(note.key, again.outdated)

    def test_no_note_without_a_clear_answer(self):
        # b6, the note's mistake, loses 8 %: neither good nor clearly bad (clear_gap, 10), so the decision position
        # makes no note (unlike a played move, the note's mistake is picked: it must stand apart too).
        _, res = self.go(clear_gap=10)
        self.assertEqual([n.key for n in res.notes], [puzzles.puzzle_key(PUZZLE_FEN, 5)])

    def test_a_sub_note_tells_no_fact_it_is_not_sure_of(self):
        # The test engine gives every line the same score and a one-move line: nothing is certain to say on either
        # card (Qxf7+ gives a bishop for a pawn, which is not why a best move is best), so every move's [%why] is its
        # win rate and line.
        _, res = self.go()
        game = chess.pgn.read_game(io.StringIO(res.notes[0].pgn))
        for tag, sans in (("[%kr 1]", {"b6", "g6", "h6"}), ("[%kr 2]", {"Qxf7+", "Nf3", "a3"})):
            tagged = next(n for n in game.mainline() if tag in n.comment)
            moves = {n.san(): n.comment for n in tagged.parent.variations}
            self.assertEqual(set(moves), sans)
            for san, comment in moves.items():
                why = re.search(r"\[%why ([^\]]*)\]", comment)
                self.assertIsNotNone(why, san)
                self.assertIn("The engine's line: ", why.group(1), san)

    def test_the_deepest_position_is_made_first_and_the_mistake_last(self):
        _, res = self.go()
        keys = [n.key for n in res.notes]
        x1 = self.pos("d8e7", "b1c3")
        self.assertEqual(keys, [puzzles.puzzle_key(fen_key(x1.fen()), x1.ply()), puzzles.puzzle_key(PUZZLE_FEN, 5)])
        sub = res.notes[0]
        dated = re.sub(r'\[Date "[^"]*"\]', '[Date "?"]', sub.pgn)  # the game is recent: its date moves
        if os.environ.get("UPDATE_GOLDEN"):
            GOLDEN_SUB.write_text(dated + "\n")
        self.assertEqual(dated + "\n", GOLDEN_SUB.read_text())  # the card's tests play it too
        self.assertEqual((sub.new_cards, sub.cards), (2, "{{c1::1::1}} {{c2::2::2}}"))
        # It starts from the position before the opponent's last move, which is its first move.
        self.assertIn('[FEN "', sub.pgn)
        games = chess.pgn.read_game(io.StringIO(sub.pgn))
        self.assertEqual(games.headers["SetUp"], "1")
        self.assertEqual(games.next().san(), "Nc3")
        mistake = games.next().next()
        self.assertEqual((mistake.san(), mistake.comment.count("[%kr 1]")), ("b6", 1))
        self.assertEqual(notes.card_ids(sub.pgn), {fen_key(x1.fen()): 1, self.q(): 2})
        self.assertIn("b6 loses 8% win rate. g6 was best.", sub.pgn)
        self.assertEqual(res.new_cards, 4)

    def q(self):
        return fen_key(self.pos("d8e7", "b1c3", "b7b6").fen())

    def test_the_mistake_is_the_non_good_move_our_games_played(self):
        # Black has two moves that are not good at the decision position: b6 (the best of them, 8 %) and a6 (9 %).
        table = self.table()
        x1 = fen_key(self.pos("d8e7", "b1c3").fen())
        table[x1] = _ev(
            ("g7g6", score_for(48)), ("h7h6", score_for(48.5)), ("b7b6", score_for(56)), ("a7a6", score_for(57))
        )
        g2 = recent(  # older: the first game's tree comes first, and reaches the position g2 played a6 in
            id="g2", end_ts=int(__import__("time").time()) - 7200, moves=SCHOLAR_MOVES[:5] + ["d8e7", "b1c3", "a7a6"]
        )
        c = seed(self, [recent(), g2])
        res = update.run(
            Config.from_dict(dict(**CFG, max_new_cards=40, clear_gap=0)),
            c,
            fetch=False,
            analyser_factory=lambda *a: FakeAnalyser(table=table),
        )
        sub = chess.pgn.read_game(io.StringIO(res.notes[0].pgn))
        self.assertEqual(sub.next().next().san(), "a6")  # played in a game, though b6 is the better mistake
        _, plain = self.go()
        self.assertEqual(chess.pgn.read_game(io.StringIO(plain.notes[0].pgn)).next().next().san(), "b6")

    def test_a_note_is_one_move_and_the_reply(self):
        _, res = self.go()
        sub = chess.pgn.read_game(io.StringIO(res.notes[0].pgn))
        mistake = sub.next().next()
        punish = mistake.variations[0]
        self.assertEqual(punish.san(), "Qxf7+")
        self.assertIn("[%kr 2]", punish.comment)
        self.assertEqual([v.san() for v in punish.variations], ["Qxf7"])  # the response, and nothing after it
        self.assertEqual(punish.variations[0].variations, [])
        alts = {v.san() for v in sub.next().variations}
        self.assertTrue({"g6", "h6"} <= alts)

    def test_no_position_is_made_twice(self):
        _, first = self.go()
        existing = {n.key: n.pgn for n in first.notes}
        _, again = self.go(existing=existing)
        self.assertEqual(again.notes, [])
        # A game that makes the mistake at the position of a note is not a new puzzle.
        g2 = recent(
            id="g2", end_ts=int(__import__("time").time()) - 60, moves=SCHOLAR_MOVES[:5] + ["d8e7", "b1c3", "b7b6"]
        )
        table = self.table()

        def an(*_):
            f = FakeAnalyser(table=table)
            f.scores[self.q()] = score_for(56)  # the bad move b6 scores as a mistake
            return f

        c = seed(self, [recent(), g2])
        res = update.run(
            Config.from_dict(dict(**CFG, max_new_cards=40)), c, fetch=False, existing=existing, analyser_factory=an
        )
        self.assertEqual(res.notes, [])

    def test_the_card_limit_is_checked_between_games(self):
        _c, res = self.go(max_new_cards=1)
        # past the limit after the deepest note (2 cards), but a puzzle is made whole: its game is not done yet
        self.assertEqual(len(res.notes), 2)
        self.assertEqual(res.notes[-1].key, puzzles.puzzle_key(PUZZLE_FEN, 5))

    def test_no_second_card_when_the_punish_position_is_a_card_already(self):
        _, first = self.go()
        # Keep only the sub-note: the root's second position (after Nf6) is free, but the sub-note's own
        # punish position is claimed by it, so a repeat makes nothing of it.
        existing = {first.notes[0].key: first.notes[0].pgn}
        _, again = self.go(existing=existing)
        self.assertEqual([n.new_cards for n in again.notes], [2])  # only the mistake's own note


class RepairTest(unittest.TestCase):
    """Notes made under older rules are rebuilt in place by the next update."""

    def run_with(self, c, table, existing=None, **kw):
        an = lambda *a: FakeAnalyser(table=table)
        return update.run(
            Config.from_dict(dict(**CFG, **kw)), c, fetch=False, existing=existing or {}, analyser_factory=an
        )

    def age(self, c):
        """As an older version left them: no rules number."""
        store = puzzles.Store(c)
        for key in store:
            p = store.get(key)
            p.rules = 0
            store.put(p)

    def test_a_missing_second_card_is_added_to_the_note(self):
        c = seed(self, [recent(url="https://lichess.org/test0001")])
        (first,) = self.run_with(c, {PUZZLE_FEN: PUNISH_TABLE[PUZZLE_FEN]}).notes  # no punishment: one card
        self.assertEqual(first.new_cards, 1)
        self.age(c)
        res = self.run_with(c, PUNISH_TABLE, {first.key: first.pgn})
        (note,) = res.notes
        self.assertEqual((note.key, note.cards, note.new_cards), (first.key, "{{c1::1::1}} {{c2::2::2}}", 1))
        self.assertEqual(res.new_cards, 1)
        # The write never reached the collection (cancelled, say): the next run offers it again.
        lost = self.run_with(c, PUNISH_TABLE, {first.key: first.pgn})
        self.assertEqual([(n.pgn, n.new_cards) for n in lost.notes], [(note.pgn, 1)])
        again = self.run_with(c, PUNISH_TABLE, {note.key: note.pgn})
        self.assertEqual(again.notes, [])

    def test_an_unaffected_note_is_not_written_again(self):
        c = seed(self, [recent(url="https://lichess.org/test0001")])
        (first,) = self.run_with(c, PUNISH_TABLE).notes
        self.age(c)
        res = self.run_with(c, PUNISH_TABLE, {first.key: first.pgn})
        self.assertEqual(res.notes, [])
        self.assertEqual(puzzles.Store(c).get(first.key).rules, puzzles.RULES)

    def test_tree_notes_are_left_alone_without_trees(self):
        tree = SubNoteTest("pos")
        table = tree.table()
        c = seed(self, [recent(url="https://lichess.org/test0001")])
        sub_note, root = self.run_with(c, table, max_new_cards=40, clear_gap=0).notes
        self.age(c)
        existing = {sub_note.key: sub_note.pgn, root.key: root.pgn}
        res = self.run_with(c, table, existing, max_new_cards=40, clear_gap=0, solution_trees=False)
        self.assertNotIn(sub_note.key, [n.key for n in res.notes])  # not rebuilt (nor removed)
        self.assertEqual(puzzles.Store(c).get(sub_note.key).rules, 0)

    def test_a_card_is_never_removed(self):
        c = seed(self, [recent(url="https://lichess.org/test0001")])
        (first,) = self.run_with(c, PUNISH_TABLE).notes
        self.age(c)
        res = self.run_with(c, {PUZZLE_FEN: PUNISH_TABLE[PUZZLE_FEN]}, {first.key: first.pgn})
        self.assertEqual(res.notes, [])
        kept = puzzles.Store(c).get(first.key)
        self.assertEqual((kept.cards, kept.rules), ("{{c1::1::1}} {{c2::2::2}}", 0))  # to be tried again

    def test_notes_inside_a_tree_are_rebuilt_and_added(self):
        tree = SubNoteTest("pos")
        table = tree.table()
        c = seed(self, [recent(url="https://lichess.org/test0001")])
        made = self.run_with(c, table, max_new_cards=40, clear_gap=0).notes
        sub_note, root = made
        self.age(c)
        # The sub note is gone, as if the old rules had cut the line before it: the repair makes it.
        res = self.run_with(c, table, {root.key: root.pgn}, max_new_cards=40, clear_gap=0)
        self.assertEqual([(n.key, n.new_cards) for n in res.notes], [(sub_note.key, 2)])
        # Both there, the sub note with a stale PGN: it is rewritten with no new card.
        self.age(c)
        store = puzzles.Store(c)
        p = store.get(sub_note.key)
        p.pgn = p.pgn.replace("[%kr 1]", "[%kr 1] The game is decided: White is winning.")
        store.put(p)
        res = self.run_with(c, table, {sub_note.key: p.pgn, root.key: root.pgn}, max_new_cards=40, clear_gap=0)
        self.assertEqual([(n.key, n.new_cards) for n in res.notes], [(sub_note.key, 0)])
        self.assertNotIn("decided", res.notes[0].pgn)
        # Only text changed: the run is still not "finished", so one with the same inputs offers it again.
        res = self.run_with(c, table, {sub_note.key: p.pgn, root.key: root.pgn}, max_new_cards=40, clear_gap=0)
        self.assertEqual([n.key for n in res.notes], [sub_note.key])

    def test_a_tree_note_without_its_mistakes_note_is_rebuilt_on_its_own(self):
        table = SubNoteTest("pos").table()
        c = seed(self, [recent(url="https://lichess.org/test0001")])
        sub_note = self.run_with(c, table).notes[0]  # the deepest note first; the mistake's note is left out below
        self.age(c)
        store = puzzles.Store(c)
        p = store.get(sub_note.key)
        p.pgn = p.pgn.replace("[%kr 1]", "[%kr 1] The game is decided: White is winning.")
        store.put(p)
        res = self.run_with(c, table, {sub_note.key: p.pgn}, max_new_cards=40)
        rebuilt = next(n for n in res.notes if n.key == sub_note.key)
        self.assertEqual(rebuilt.new_cards, 0)
        self.assertNotIn("decided", rebuilt.pgn)
        self.assertEqual(notes.card_ids(rebuilt.pgn), notes.card_ids(sub_note.pgn))


class ManageTest(unittest.TestCase):
    """The manage stage's settings: updating notes and tags, and listing the notes no longer maintained."""

    run_with = RepairTest.run_with
    age = RepairTest.age

    def old_note(self, url="https://lichess.org/test0001"):
        c = seed(self, [recent(url=url)])
        (first,) = self.run_with(c, {PUZZLE_FEN: PUNISH_TABLE[PUZZLE_FEN]}).notes  # one card: the repair adds one
        self.age(c)
        return c, first

    def test_notes_from_before_puzzle_keys_are_outdated(self):
        c, first = self.old_note()
        res = self.run_with(c, PUNISH_TABLE, {first.key: first.pgn, "legacy:42": "1. e4 *"})
        self.assertEqual([n.key for n in res.notes], [first.key])  # rebuilt
        self.assertEqual(res.outdated, ["legacy:42"])

    def test_a_note_whose_game_is_gone_is_outdated(self):
        c, first = self.old_note()
        gone = seed(self, [recent(url="https://lichess.org/other")])  # the note's game isn't among the games
        puzzles.Store(gone).put(puzzles.Store(c).get(first.key))
        res = self.run_with(gone, PUNISH_TABLE, {first.key: first.pgn})
        self.assertNotIn(first.key, [n.key for n in res.notes])
        self.assertEqual(res.outdated, [first.key])

    def test_a_note_with_only_older_texts_is_not_outdated(self):
        # Rules after ANALYSIS_RULES change only the texts (#96): such a note whose game is gone stays right.
        c, first = self.old_note()
        store = puzzles.Store(c)
        p = store.get(first.key)
        p.rules = puzzles.ANALYSIS_RULES
        store.put(p)
        gone = seed(self, [recent(url="https://lichess.org/other")])
        puzzles.Store(gone).put(p)
        res = self.run_with(gone, PUNISH_TABLE, {first.key: first.pgn})
        self.assertEqual(res.outdated, [])

    def test_notes_left_alone_when_not_updating(self):
        c, first = self.old_note()
        res = self.run_with(c, PUNISH_TABLE, {first.key: first.pgn}, update_notes=False)
        self.assertEqual((res.notes, res.outdated), ([], [first.key]))  # not rebuilt: from an older version

    def test_tags_kept_when_not_updating_them(self):
        c, first = self.old_note()
        (note,) = self.run_with(c, PUNISH_TABLE, {first.key: first.pgn}, update_tags=False).notes
        self.assertEqual((note.key, note.retag, note.new_cards), (first.key, False, 1))
        fresh = self.run_with(seed(self, [recent()]), PUNISH_TABLE, update_tags=False).notes
        self.assertTrue(all(n.retag for n in fresh))  # a new note always gets its tags


class StatsTest(unittest.TestCase):
    def test_collect_counts_moves_by_side(self):
        a = game_from(SICILIAN, white=False, id="s1", end_ts=200)
        b = game_from(FRENCH, white=True, id="f1", end_ts=100)  # the user is White here
        by_ply = stats.collect([a, b])
        start = by_ply[0][fen_key(chess.Board().fen())]
        self.assertEqual({u: (st.mine, st.opp) for u, st in start.moves.items()}, {"e2e4": (1, 1)})
        after_e4 = by_ply[1][fen_key(board_at(SICILIAN, 1).fen())]
        self.assertEqual({u: (st.mine, st.opp) for u, st in after_e4.moves.items()}, {"c7c5": (1, 0), "e7e6": (0, 1)})
        self.assertEqual(after_e4.moves["c7c5"].mine_game, a)  # the newest game that played it

    def test_positions_are_matched_whatever_the_ply_and_count_each_game_once(self):
        a = game_from(SICILIAN, white=False, id="s1", end_ts=200, result="1-0")
        b = game_from(["g1f3", "g8f6", "e2e4", "e7e5"], white=True, id="x", result="1/2-1/2")
        c = game_from(["e2e4", "e7e5", "g1f3", "g8f6"], white=True, id="y", result="0-1")  # 1.e4 e5 2.Nf3 Nf6
        pos = stats.collect_positions([a, b, c])
        start = pos[fen_key(chess.Board().fen())]
        self.assertEqual((start.reached, {u: m.games for u, m in start.moves.items()}), (3, {"e2e4": 2, "g1f3": 1}))
        self.assertEqual(
            {u: (m.white, m.draw, m.black) for u, m in start.moves.items()}, {"e2e4": (1, 0, 1), "g1f3": (0, 1, 0)}
        )
        # After 1.e4 e5 2.Nf3 Nf6 and 1.Nf3 Nf6 2.e4 e5: the same position at the same ply, two games.
        meet = pos[fen_key(board_at(["e2e4", "e7e5", "g1f3", "g8f6"], 4).fen())]
        self.assertEqual(meet.reached, 2)
        t = start.totals()
        self.assertEqual((t.games, t.white, t.draw, t.black), (3, 1, 1, 1))

    def test_a_game_that_repeats_a_position_counts_once(self):
        g = game_from(["g1f3", "g8f6", "f3g1", "f6g8", "g1f3"], white=True, id="r", result="1-0")
        start = stats.collect_positions([g])[fen_key(chess.Board().fen())]
        self.assertEqual(start.reached, 1)
        self.assertEqual(start.moves["g1f3"].games, 1)

    def test_unfinished_games_count_as_played_not_as_a_result(self):
        a = game_from(FRENCH, white=True, id="a", result="*")
        b = game_from(FRENCH, white=True, id="b", result="1-0")
        pos = stats.collect_positions([a, b])[fen_key(chess.Board().fen())]
        self.assertEqual((pos.moves["e2e4"].games, pos.moves["e2e4"].decided), (2, 1))


class StatsViewTest(unittest.TestCase):
    def pos(self, games):
        return stats.collect_positions(games)[fen_key(chess.Board().fen())]

    def test_percentages_always_add_up_to_100(self):
        for parts in ([1, 1, 1], [5, 3, 4], [1, 0, 0], [7, 2, 2], [0, 0, 0]):
            got = statsview.percents(parts)
            self.assertEqual(sum(got), 100 if sum(parts) else 0, parts)
        self.assertEqual(statsview.percents([1, 1, 1]), [34, 33, 33])

    def test_a_position_needs_two_distinct_games(self):
        one = self.pos([game_from(FRENCH, white=True, id="a")])
        self.assertEqual(statsview.section(1, one), "")
        self.assertEqual(statsview.section(1, None), "")
        two = self.pos([game_from(FRENCH, white=True, id="a"), game_from(FRENCH, white=True, id="b")])
        self.assertIn('<div class="kr-stats" data-card="1">', statsview.section(1, two))

    def test_rows_bars_and_badges(self):
        games = (
            [game_from(["e2e4"], white=True, id=f"e{i}", result="1-0") for i in range(3)]
            + [game_from(["e2e4"], white=True, id="ed", result="1/2-1/2")]
            + [game_from(["d2d4"], white=True, id="d1", result="0-1"), game_from(["a2a3"], white=True, id="a1")]
        )
        html_ = statsview.section(1, self.pos(games), nags={"e2e4": GOOD, "a2a3": MISTAKE}, mistake="a2a3")
        self.assertIn("6 games reached this position · White 4 (67%) · draws 1 (17%) · Black 1 (16%)", html_)
        self.assertIn('<span class="kr-stat-move">e4<b class="kr-stat-nag">!</b></span>', html_)
        self.assertIn("4 games · 67%", html_)
        self.assertLess(html_.index("e4"), html_.index("d4"))  # most played first
        self.assertIn("kr-stat-row kr-good", html_)
        self.assertIn("kr-stat-row kr-bad", html_)  # the mistake
        self.assertIn('title="White 3 · draws 1 · Black 0"', html_)  # e4: 4 games, 1 draw, no Black win

    def test_only_six_rows_and_the_rest_in_one(self):
        first = ["a2a3", "b2b3", "c2c3", "d2d3", "e2e3", "f2f3", "g2g3", "h2h3"]
        games = [game_from([m], white=True, id=f"g{i}", result="1-0") for i, m in enumerate(first)]
        html_ = statsview.section(1, self.pos(games))
        self.assertEqual(html_.count('<div class="kr-stat-row'), 7)
        self.assertIn("other 2 moves", html_)

    def test_small_segments_have_no_label_and_a_section_names_its_card(self):
        games = [game_from(["e2e4"], white=True, id=f"w{i}", result="1-0") for i in range(30)]
        games.append(game_from(["e2e4"], white=True, id="b", result="0-1"))
        h = statsview.section(2, self.pos(games), heading="After the mistake: ")
        self.assertIn('data-card="2"', h)
        self.assertIn("After the mistake: 31 games reached this position", h)
        self.assertIn('<i class="b" style="width:3%"></i>', h)  # no label under 8 %


class SimilarTest(unittest.TestCase):
    def boards(self, a, b):
        return board_at(a, len(a)), board_at(b, len(b))

    def test_similar_means_same_side_and_few_squares(self):
        scholar, bishop_b5 = self.boards(SCHOLAR_MOVES[:5], B_MOVES[:5])
        self.assertTrue(similar.is_similar(scholar, bishop_b5))
        self.assertFalse(similar.is_similar(scholar, board_at(SCHOLAR_MOVES, 4)))  # the other side to move
        self.assertFalse(similar.is_similar(scholar, chess.Board()))
        self.assertTrue(similar.is_similar(scholar, scholar))  # the same position at another ply

    def test_describe(self):
        scholar, bishop_b5 = self.boards(SCHOLAR_MOVES[:5], B_MOVES[:5])
        self.assertEqual(similar.describe(scholar, bishop_b5), "the white bishop on c4 was on b5")
        a = chess.Board("4k3/8/8/8/8/8/P7/4K3 w - - 0 1")
        b = chess.Board("4k3/8/8/8/8/8/PP6/4K3 w - - 0 1")
        self.assertEqual(similar.describe(a, b), "there was a white pawn on b2")
        c = chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
        self.assertEqual(similar.describe(a, c), "the white pawn on a2 was gone")
        self.assertIn("same position", similar.describe(a, a))

    def test_comments(self):
        w = "the pawn was on h4"
        self.assertEqual(similar.comment("Ng4", True, True, w), "Ng4 would also be a good move if the pawn was on h4.")
        self.assertEqual(similar.comment("Ng4", True, False, w), "Ng4 would not be a good move if the pawn was on h4.")
        self.assertEqual(
            similar.comment("Be3", False, True, w), "Be3 is not a good move, but it would be if the pawn was on h4."
        )
        self.assertEqual(
            similar.comment("Be3", False, False, w), "Be3 would still be a bad move if the pawn was on h4."
        )


class AnalyserTest(unittest.TestCase):
    """The analyser and the engine wrapper, with the engine process replaced by scripted answers."""

    def engine(self, cache, depth=13):
        from knightly.engine.analyse import Engine

        class Proc:
            def __init__(self):
                self.searches = []

            def analysis(self, board, limit, multipv, root_moves=None):
                self.searches.append((limit.depth, multipv))
                return FakeAnalysis([sf_info(limit.depth)])

        eng = Engine(Config.from_dict({"sf_depth": depth}), cache)
        proc = Proc()
        eng.pool.inject(proc)
        return eng, proc

    def test_every_legal_move_is_searched_at_the_fixed_depth(self):
        eng, proc = self.engine(tmpcache(self), depth=18)
        eng.evaluate(chess.Board())
        self.assertEqual(proc.searches, [(18, 20)])  # depth 18, one line per legal move (20 at the start)
        b = chess.Board("rnbqkbnr/pppp1ppp/8/4p2Q/4P3/8/PPPP1PPP/RNB1KBNR b KQkq - 1 2")
        eng.evaluate(b)
        self.assertEqual(proc.searches[-1], (18, 26))

    def test_cached_search_is_reused_when_deep_enough(self):
        c = tmpcache(self)
        eng, proc = self.engine(c, depth=13)
        b = chess.Board()
        c.put_eval(fen_key(b.fen()), Eval(13, [Line(S(1, 1, 998, 1), ["d2d4"])], "stockfish"))
        self.assertEqual(eng.evaluate(b).lines[0].moves, ["d2d4"])  # as deep as asked: no search
        self.assertEqual(proc.searches, [])
        deeper, proc2 = self.engine(c, depth=20)
        self.assertEqual(deeper.evaluate(b).lines[0].moves, ["e2e4"])  # asked for more: searched again
        self.assertEqual(proc2.searches, [(20, 20)])
        self.assertEqual(c.get_eval(fen_key(b.fen()), min_effort=20).lines[0].moves, ["e2e4"])  # and kept

    def stream_engine(self, cache, script):
        """An engine whose process answers `script(board, multipv, root)` → infos, recording each search."""
        from knightly.engine.analyse import Engine

        class Proc:
            def __init__(self):
                self.searches = []
                self.runs = []

            def analysis(self, board, limit, multipv, root_moves=None):
                only = [m.uci() for m in root_moves] if root_moves else None
                self.searches.append((limit.nodes, multipv, only))
                run = FakeAnalysis(script(board, multipv, only))
                self.runs.append(run)
                return run

        eng = Engine(Config(), cache)
        proc = Proc()
        eng.pool.inject(proc)
        return eng, proc

    @staticmethod
    def mpv(depth, k, move, win=300, mate=None, nodes=None, **kw):
        """One line of a MultiPV report: `win` per mille wins for White (draws for the rest, no losses)."""
        import chess.engine

        info = sf_info(depth, move=move, nodes=nodes or depth * 1000)
        info["multipv"] = k
        info["wdl"] = chess.engine.PovWdl(chess.engine.Wdl(win, 1000 - win, 0), chess.WHITE)
        if mate is not None:
            info["score"] = chess.engine.PovScore(chess.engine.Mate(mate), chess.WHITE)
        info.update(kw)
        return info

    def steady(self, depths=20, a="e2e4", b="d2d4", wa=300, wb=290):
        return [i for d in range(1, depths + 1) for i in (self.mpv(d, 1, a, wa), self.mpv(d, 2, b, wb))]

    def test_annotation_stops_once_the_grades_settle(self):
        from knightly.engine import stopping

        eng, proc = self.stream_engine(tmpcache(self), lambda *_: self.steady())
        ev = eng.annotate(chess.Board())
        self.assertEqual(proc.searches, [(stopping.N_MAX, 2, None)])  # two lines, capped in nodes only
        self.assertEqual((ev["depth"], ev["why"]), (stopping.D_MIN, "stable"))  # same decision at 5 and 6
        self.assertTrue(proc.runs[0].stopped)
        self.assertEqual([l.moves[0] for l in ev["lines"]], ["e2e4", "d2d4"])
        self.assertEqual({l.depth for l in ev["lines"]}, {stopping.D_MIN})

    def test_annotation_goes_on_while_the_decision_changes(self):
        def script(*_):
            out = []
            for d in range(1, 21):
                best = "e2e4" if d < 6 else "d2d4"  # the best move changes at depth 6
                out += [self.mpv(d, 1, best, 300), self.mpv(d, 2, "g1f3", 290)]
            return out

        eng, _ = self.stream_engine(tmpcache(self), script)
        ev = eng.annotate(chess.Board())
        self.assertEqual((ev["depth"], ev["lines"][0].moves[0]), (7, "d2d4"))  # 5 and 6 differ, 6 and 7 agree

    def test_a_partial_report_or_a_bound_is_no_checkpoint(self):
        def script(*_):
            out = self.steady(5)
            out += [self.mpv(6, 1, "e2e4", 300), self.mpv(5, 2, "d2d4", 290)]  # line 2 not redone at 6 yet
            out += [self.mpv(7, 1, "e2e4", 300, lowerbound=True), self.mpv(7, 2, "d2d4", 290)]
            out += [self.mpv(8, 1, "e2e4", 300), self.mpv(8, 2, "d2d4", 290)]
            out += [self.mpv(9, 1, "e2e4", 300), self.mpv(9, 2, "d2d4", 290)]
            return out

        eng, _ = self.stream_engine(tmpcache(self), script)
        self.assertEqual(eng.annotate(chess.Board())["depth"], 8)  # 5 and 8 are the checkpoints that agree

    def test_a_mate_score_stops_at_once(self):
        def script(*_):
            return [self.mpv(1, 1, "e2e4", 300), self.mpv(1, 2, "d2d4", 290)] + [
                self.mpv(2, 1, "e2e4", 1000, mate=3),
                self.mpv(2, 2, "d2d4", 290),
            ]

        eng, _ = self.stream_engine(tmpcache(self), script)
        ev = eng.annotate(chess.Board())
        self.assertEqual((ev["depth"], ev["why"]), (2, "mate"))

    def test_the_node_cap_stops_a_search_that_never_settles(self):
        from knightly.engine import stopping

        def script(*_):
            out = []
            for d in range(1, 30):
                best = "e2e4" if d % 2 else "d2d4"  # flips every depth
                nodes = d * stopping.N_MAX // 20
                out += [self.mpv(d, 1, best, 300, nodes=nodes), self.mpv(d, 2, "g1f3", 290, nodes=nodes)]
            return out

        eng, _ = self.stream_engine(tmpcache(self), script)
        ev = eng.annotate(chess.Board())
        self.assertEqual((ev["depth"], ev["why"]), (20, "capped"))

    def test_annotation_is_cached_and_can_go_deeper(self):
        from knightly.engine import stopping

        c = tmpcache(self)
        eng, proc = self.stream_engine(c, lambda *_: self.steady())
        eng.annotate(chess.Board())
        eng.annotate(chess.Board())
        self.assertEqual(len(proc.searches), 1)  # the second is the cache's
        ev = eng.annotate(chess.Board(), deeper=stopping.EXTEND)
        self.assertEqual(
            (len(proc.searches), ev["depth"], ev["why"]), (2, stopping.D_MIN + stopping.EXTEND, "deepened")
        )
        self.assertEqual(c.get_game_eval(fen_key(chess.Board().fen()), stopping.VERSION)["depth"], 8)

    def test_a_played_move_outside_the_two_lines_is_searched_on_its_own(self):
        def script(board, multipv, only):
            if only:
                return [i for d in range(1, 21) for i in [self.mpv(d, 1, only[0], 200)]]
            return self.steady()

        c = tmpcache(self)
        eng, proc = self.stream_engine(c, script)
        best, lines = eng.scan(chess.Board(), ["e2e4", "a2a3"])
        self.assertEqual([s[1:] for s in proc.searches], [(2, None), (1, ["a2a3"])])
        self.assertEqual((best.moves[0], sorted(lines)), ("e2e4", ["a2a3", "e2e4"]))
        self.assertLess(lines["a2a3"].score.win_pct(), best.score.win_pct())
        eng.scan(chess.Board(), ["a2a3"])
        self.assertEqual(len(proc.searches), 2)  # both cached with the position

    def test_top_lines_are_the_annotation_search(self):
        eng, proc = self.stream_engine(tmpcache(self), lambda *_: self.steady())
        ev = eng.top(chess.Board(), 2)
        self.assertEqual([l.moves[0] for l in ev.lines], ["e2e4", "d2d4"])
        eng.top(chess.Board(), 1)
        self.assertEqual(len(proc.searches), 1)

    def test_a_full_search_answers_a_scan_for_free(self):
        c = tmpcache(self)
        eng, proc = self.stream_engine(c, lambda *_: self.steady())
        b = chess.Board()
        c.put_eval(
            fen_key(b.fen()),
            Eval(
                13, [Line(S(10, 1, 998, 1), ["e2e4"]), Line(S(5, 1, 998, 1), ["d2d4"]), Line(S(1, 1, 998, 1), ["a2a3"])]
            ),
        )
        best, lines = eng.scan(b, ["d2d4"])
        self.assertEqual(proc.searches, [])
        self.assertEqual((best.moves[0], list(lines)), ("e2e4", ["d2d4"]))

    def test_top_lines_come_from_a_full_search_when_there_is_one(self):
        c = tmpcache(self)
        eng, proc = self.stream_engine(c, lambda *_: self.steady())
        b = chess.Board()
        c.put_eval(
            fen_key(b.fen()),
            Eval(
                13, [Line(S(10, 1, 998, 1), ["e2e4"]), Line(S(5, 1, 998, 1), ["d2d4"]), Line(S(1, 1, 998, 1), ["a2a3"])]
            ),
        )
        self.assertEqual([l.moves[0] for l in eng.top(b, 2).lines], ["e2e4", "d2d4"])
        self.assertEqual(proc.searches, [])

    def test_finished_games_are_not_searched(self):
        from knightly.engine.analyse import Analyser

        an = Analyser(Config.from_dict({"stockfish_path": "x"}), tmpcache(self))
        mated = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
        ev = an.evaluate(mated)
        self.assertEqual((ev.source, ev.lines[0].moves, ev.lines[0].score.cp), ("rules", [], -10000))
        self.assertEqual(an.sf.pool.started, 0)  # no engine process was needed

    def test_cached_never_searches(self):
        from knightly.engine.analyse import Analyser

        c = tmpcache(self)
        an = Analyser(Config.from_dict({"stockfish_path": "x", "sf_depth": 13}), c)
        b = chess.Board()
        self.assertIsNone(an.cached(b))
        c.put_eval(fen_key(b.fen()), Eval(12, [Line(S(1, 1, 998, 1), ["d2d4"])]))
        self.assertIsNone(an.cached(b))  # shallower than the configured depth
        c.put_eval(fen_key(b.fen()), Eval(13, [Line(S(1, 1, 998, 1), ["d2d4"])]))
        self.assertEqual(an.cached(b).lines[0].moves, ["d2d4"])

    def test_flat_settings_go_to_their_sections(self):
        cfg = Config.from_dict({"lichess_user": "me", "sf_depth": 20, "min_loss": 3, "max_new_cards": 4, "hash_mb": 8})
        self.assertEqual(
            (cfg.extract.first("lichess"), cfg.annotate.sf_depth, cfg.select.min_loss),
            ("me", 20, 3),
        )
        self.assertEqual((cfg.build.max_new_cards, cfg.engine.hash_mb), (4, 8))
        self.assertEqual(Config.from_dict(cfg.to_dict()), cfg)  # the sectioned form reads back the same
        self.assertEqual(Config.from_dict(cfg.flat()), cfg)

    def test_a_section_wins_over_a_flat_key(self):
        cfg = Config.from_dict({"sf_depth": 12, "annotate": {"sf_depth": 18}})
        self.assertEqual(cfg.annotate.sf_depth, 18)

    def test_fingerprint_per_section(self):
        base = Config()
        deeper = Config.from_dict({"sf_depth": 20})
        self.assertNotEqual(base.fingerprint("annotate"), deeper.fingerprint("annotate"))
        self.assertEqual(base.fingerprint("select", "build"), deeper.fingerprint("select", "build"))
        token = Config.from_dict({"lichess_token": "secret"})
        self.assertEqual(base.fingerprint(), token.fingerprint())  # secrets never count

    def test_old_engine_path_setting(self):
        self.assertEqual(
            Config.from_dict({"engine_path": "/usr/bin/stockfish"}).engine.stockfish_path, "/usr/bin/stockfish"
        )
        self.assertEqual(Config.from_dict({"engine_path": "a", "stockfish_path": "b"}).engine.stockfish_path, "b")

    def test_removed_settings_are_ignored(self):
        cfg = Config.from_dict({"use_lc0": True, "lc0_path": "/x", "deep_multipv": 3, "sf_depth": 18})
        self.assertEqual(cfg.annotate.sf_depth, 18)  # the old Lc0 and line-count keys are simply dropped


class EngineTest(unittest.TestCase):
    def test_pick_asset(self):
        assets = [
            {"name": n}
            for n in (
                "stockfish-linux-x86-64-universal.tar.gz",
                "stockfish-linux-arm64-universal.tar.gz",
                "stockfish-macos-universal.tar.gz",
                "stockfish-windows-x86-64-universal.zip",
            )
        ]
        self.assertEqual(install.pick_asset(assets, "linux", "x86_64")["name"], assets[0]["name"])
        self.assertEqual(install.pick_asset(assets, "linux", "aarch64")["name"], assets[1]["name"])
        self.assertEqual(install.pick_asset(assets, "darwin", "arm64")["name"], assets[2]["name"])
        self.assertEqual(install.pick_asset(assets, "win32", "AMD64")["name"], assets[3]["name"])
        self.assertIsNone(install.pick_asset(assets, "linux", "riscv64"))

    def test_safe_extract_refuses_traversal(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d)
        evil = d / "evil.tar"
        payload = d / "p"
        payload.write_text("x")
        with tarfile.open(evil, "w") as t:
            t.add(payload, arcname="../escaped")
        with self.assertRaises(ValueError):
            install._safe_extract(evil, d / "out")

    @unittest.skipIf(sys.platform == "win32", "uses a shebang script")
    def test_probe_and_discover_fake_engine(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d)

        def fake(name: str, wdl: bool) -> Path:
            opt = "print('option name UCI_ShowWDL type check default false'); " if wdl else ""
            p = d / name
            p.write_text(
                f"#!{sys.executable}\nimport sys\nfor l in sys.stdin:\n"
                f"    if l.strip()=='uci': print('id name {name}'); {opt}print('uciok'); sys.stdout.flush()\n"
                "    if l.strip()=='quit': break\n"
            )
            p.chmod(p.stat().st_mode | stat.S_IXUSR)
            return p

        good = fake("stockfish-wdl", True)
        old = fake("stockfish-old", False)
        other = fake("stockfish-komodo", True)
        other.write_text(other.read_text().replace("id name stockfish-komodo", "id name Komodo 14"))
        self.assertEqual(discover.probe(str(good)), "stockfish-wdl")
        self.assertIsNone(discover.probe(str(old)))  # no UCI_ShowWDL: not supported
        self.assertEqual(discover.probe_details(str(old)), ("stockfish-old", False))
        found = [(e.name, e.found_in) for e in discover.discover(engines_dir=str(d))]
        self.assertIn(("stockfish-wdl", "downloaded"), found)
        self.assertNotIn(("stockfish-old", "downloaded"), found)
        self.assertIsNone(discover.probe(str(other)))  # only Stockfish is supported
        self.assertFalse(discover.is_stockfish("Lc0 v0.32.1"))
        self.assertTrue(discover.is_stockfish("Stockfish 19"))
        not_engine = d / "nope"
        not_engine.write_text("#!/bin/sh\necho hello\n")
        not_engine.chmod(0o755)
        self.assertIsNone(discover.probe_details(str(not_engine)))


if __name__ == "__main__":
    unittest.main()
