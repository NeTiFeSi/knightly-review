"""Clock times: read from each source, kept with the game, downloaded again once for games stored without them,
written into the export, and the "low on time" tag of a puzzle."""

from __future__ import annotations

import io
import json
import unittest

import chess.pgn
from helpers import FIXTURES, FakeResponse, FakeSession
from knightly import export, notes
from knightly.model import CardSpec, Choice, Game, Score
from knightly.sources import chesscom, lichess, pgn
from test_core import tmpcache

MOVES = ["e2e4", "e7e5", "g1f3", "b8c6"]


def game(clocks, start=180.0, time_class="blitz", **kw) -> Game:
    return Game(
        "lichess",
        "g1",
        "",
        "A",
        "B",
        True,
        0,
        "*",
        list(MOVES),
        time_class=time_class,
        clocks=clocks,
        clock_start=start,
        **kw,
    )


class LowOnTimeTest(unittest.TestCase):
    def test_the_clock_before_a_move(self):
        g = game([179.0, 178.5, 20.0, 5.0])
        self.assertEqual([g.clock_before(p) for p in range(4)], [180.0, 180.0, 179.0, 178.5])
        self.assertIsNone(g.clock_before(6))
        self.assertIsNone(game([]).clock_before(2))  # no clocks

    def test_under_thirty_seconds_or_a_tenth_of_the_start(self):
        g = game([179.0, 178.5, 17.0, 25.0, 1.0, 1.0])
        self.assertEqual([g.low_on_time(p) for p in (2, 4, 5)], [False, True, False])  # 18 s in a 3-minute game
        rapid = game([600, 600, 29.0, 600], start=600)
        self.assertTrue(rapid.low_on_time(4))  # 30 s from 5 minutes on
        self.assertIsNone(game([]).low_on_time(4))
        self.assertIsNone(game([1, 1, 1, 1], time_class="correspondence").low_on_time(3))


class SourcesTest(unittest.TestCase):
    def setUp(self):
        self.lines = (FIXTURES / "lichess_games.ndjson").read_text().splitlines()

    def test_lichess(self):
        d = json.loads(self.lines[0])
        n = len(d["moves"].split())
        d = {**d, "clocks": [18003 - 100 * i for i in range(n)], "clock": {"initial": 180, "increment": 2}}
        g = lichess.parse_game(d, "KnightlyMe")
        self.assertEqual((g.clocks[:2], g.clock_start, g.clock_increment), ([180.03, 179.03], 180.0, 2.0))
        self.assertEqual(lichess.parse_game(json.loads(self.lines[0]), "KnightlyMe").clocks, [])

    def test_pgn_and_chesscom(self):
        text = '[White "A"]\n[Black "B"]\n[TimeControl "180+2"]\n\n1. e4 { [%clk 0:02:59.9] } e5 { [%clk 0:03:00] } *'
        g = pgn.parse_game(chess.pgn.read_game(io.StringIO(text)))
        self.assertEqual((g.clocks, g.clock_start, g.clock_increment), ([179.9, 180.0], 180.0, 2.0))
        bare = pgn.parse_game(
            chess.pgn.read_game(io.StringIO('[TimeControl "1/86400"]\n\n1. e4 { [%clk 1:00:00] } e5 *'))
        )
        self.assertEqual((bare.clocks, bare.clock_start), ([], 0.0))  # every move needs one
        month = json.loads((FIXTURES / "chesscom_2026_10.json").read_text())
        d = {**month["games"][0], "time_class": "blitz"}  # the fixture's games are daily ones
        user = d["white"]["username"]
        played = chess.pgn.read_game(io.StringIO(d["pgn"]))
        for node in played.mainline():
            node.set_clock(60)
        timed = str(played)
        g = chesscom.parse_game({**d, "pgn": timed, "time_control": "180"}, user)
        self.assertEqual((set(g.clocks), g.clock_start), ({60.0}, 180.0))

    def test_stored_game_gets_its_clocks_once(self):
        c = tmpcache(self)
        self.assertEqual(c.put_games([game([])]), 1)
        self.assertEqual(c.put_games([game([179.0, 178.0, 177.0, 176.0])]), 0)  # not new
        (g,) = c.games_from("lichess")
        self.assertEqual(g.clocks[0], 179.0)
        c.put_games([game([1.0, 1.0, 1.0, 1.0])])  # a game with its clocks keeps them
        self.assertEqual(c.games_from("lichess")[0].clocks[0], 179.0)

    def test_lichess_fetches_the_look_back_again_once_for_the_clocks(self):
        c = tmpcache(self)
        body = ("\n".join(self.lines) + "\n").encode()
        s = FakeSession([("/api/games/user/", FakeResponse(200, body))])
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30)
        self.assertEqual(s.requests[0][1]["params"]["clocks"], "true")
        floor = c.get("floor:lichess:knightlyme")
        c.set("clocks:lichess:knightlyme", None)  # as an older version left it
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30)
        self.assertLessEqual(abs(s.requests[1][1]["params"]["since"] - floor), 5000)  # the whole look-back again
        lichess.fetch(c, "KnightlyMe", session=s, history_days=30)
        self.assertGreater(s.requests[2][1]["params"]["since"], floor + 5000)  # then incremental

    def test_chesscom_fetches_the_months_again_once(self):
        c = tmpcache(self)
        base = "https://api.chess.com/pub/player/knightlyme/games/"
        s = FakeSession(
            [
                ("/games/archives", FakeResponse(200, {"archives": [base + "2026/09"]})),
                ("/games/2026/09", FakeResponse(200, {"games": []}, {"ETag": "x"})),
            ]
        )
        now = 1793000000  # 2026-10-26
        chesscom.fetch(c, "KnightlyMe", session=s, history_days=60, now=now)
        chesscom.fetch(c, "KnightlyMe", session=s, history_days=60, now=now)
        self.assertEqual(sum(u.endswith("2026/09") for u, _ in s.requests), 1)  # a finished month: once
        c.set("chesscom_clocks:knightlyme", None)  # as an older version left it
        chesscom.fetch(c, "KnightlyMe", session=s, history_days=60, now=now)
        sept = [kw for u, kw in s.requests if u.endswith("2026/09")]
        self.assertEqual(len(sept), 2)
        self.assertNotIn("If-None-Match", sept[1]["headers"])  # not answered by a 304

    def test_pgn_files_read_again_once(self):
        import tempfile
        from pathlib import Path

        c = tmpcache(self)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = Path(d.name) / "g.pgn"
        f.write_text('[White "A"]\n[Black "B"]\n\n1. e4 { [%clk 0:01:00] } e5 { [%clk 0:01:00] } *\n')
        self.assertEqual(pgn.fetch(c, [str(f)]), 1)
        c.set(pgn.CLOCKS_KEY, None)
        c._conn().execute("UPDATE games SET data=json_set(data, '$.clocks', json('[]'))").connection.commit()
        pgn.fetch(c, [str(f)])
        self.assertEqual(c.games_from("pgn")[0].clocks, [60.0, 60.0])


class OutputTest(unittest.TestCase):
    def test_export_writes_the_clock(self):
        text = export.game_pgn(game([179.0, 178.5, 12.3, 5.0], clock_increment=2))
        self.assertIn('[TimeControl "180+2"]', text)
        self.assertIn("1. e4 { [%clk 0:02:59] } 1... e5 { [%clk 0:02:58.5] }", text)

    def test_puzzle_played_low_on_time_is_tagged(self):
        card = lambda ply: CardSpec(
            fen_key="k", ply=ply, played=Choice(move="x", nag=4, score=Score(cp=0)), alternatives=[], loss=30
        )
        g = game([179.0, 10.0, 9.0, 5.0], time_class="blitz")  # Black had 10 s before 2...Nc6
        self.assertIn("knightly::clock::low", notes._tags([(g, card(3))]))
        self.assertNotIn("knightly::clock::low", notes._tags([(g, card(2))]))


if __name__ == "__main__":
    unittest.main()


class DashboardClockTest(unittest.TestCase):
    def test_low_on_time_section(self):
        import dataclasses

        from helpers import FakeAnalyser
        from knightly import dashboard
        from knightly.config import Config
        from knightly.supervisor import Supervisor
        from test_core import CFG, PUNISH_TABLE, recent, seed
        from test_supervisor import context

        g = recent()  # the scholar's mate, you playing Black (3...Nf6?? at ply 5)
        n = len(g.moves)
        c = seed(self, [dataclasses.replace(g, clocks=[100.0] * 3 + [5.0] * (n - 3), clock_start=180.0)])
        cfg = Config.from_dict(CFG)
        Supervisor(context(c, cfg, lambda *a: FakeAnalyser(table=PUNISH_TABLE))).run_stage("annotate")
        st = dashboard.collect(cfg, c)
        self.assertEqual((st.clock["ok"].moves, st.clock["low"].moves, st.clock["low"].blunders), (2, 1, 1))
        self.assertIn("Low on time", dashboard.render(st))
        self.assertNotIn("Low on time", dashboard.render(dashboard.Stats()))
