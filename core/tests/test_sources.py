"""Downloading games from Lichess and Chess.com, against fake responses."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from helpers import FIXTURES, FakeResponse, FakeSession
from knightly import http, sources
from knightly.cache import SqliteCache
from knightly.sources import chesscom, lichess, pgn


def tmpcache(test: unittest.TestCase) -> SqliteCache:
    import shutil
    import tempfile

    d = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, d)
    c = SqliteCache(d / "cache.sqlite")
    test.addCleanup(c.close)
    return c


FRENCH = ["e2e4", "e7e6", "d2d4", "d7d5"]

PGN_TEXT = """[Event "Club championship"]
[Site "?"]
[Date "2024.03.??"]
[White "Somebody"]
[Black "KnightlyMe"]
[Result "0-1"]
[TimeControl "600+5"]

1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0

[Event "Rated Blitz game"]
[Site "https://lichess.org/abcdefgh"]
[UTCDate "2025.01.02"]
[UTCTime "10:20:30"]
[White "Carlsen, Magnus"]
[Black "Nakamura, Hikaru"]
[Result "1/2-1/2"]
[TimeControl "180+0"]

1. d4 d5 1/2-1/2

[Event "From a position"]
[SetUp "1"]
[FEN "8/8/8/8/8/8/4K3/4k3 w - - 0 1"]
[Result "*"]

1. Kd3 *
"""


def tmpdir(test: unittest.TestCase) -> Path:
    d = tempfile.TemporaryDirectory()
    test.addCleanup(d.cleanup)
    return Path(d.name)


def cache_in(test: unittest.TestCase, folder: Path) -> SqliteCache:
    c = SqliteCache(folder / "c.sqlite")
    test.addCleanup(c.close)
    return c


class PgnTest(unittest.TestCase):
    def test_games_are_read_once_and_skipped_when_not_from_the_start(self):
        d = tmpdir(self)
        (d / "in").mkdir()
        (d / "in" / "games.PGN").write_text(PGN_TEXT)
        (d / "in" / "notes.txt").write_text("not a pgn")
        c = cache_in(self, d)
        self.assertEqual(pgn.fetch(c, [str(d / "in")]), 2)
        self.assertEqual(pgn.fetch(c, [str(d / "in")]), 0)  # unchanged: not read again
        games = {g.white: g for g in c.games_from("pgn")}
        club, master = games["Somebody"], games["Carlsen, Magnus"]
        self.assertEqual((club.time_class, master.time_class), ("rapid", "blitz"))
        self.assertEqual(club.end_ts, 1709251200)  # 2024-03-01: an unknown day counts as the first
        self.assertEqual(master.end_ts, 1735813230)
        self.assertEqual((master.url, master.rated, club.url), ("https://lichess.org/abcdefgh", True, ""))
        # The same game in another file is stored once.
        (d / "copy.pgn").write_text(PGN_TEXT)
        self.assertEqual(pgn.fetch(c, [str(d / "in"), str(d / "copy.pgn")]), 0)

    def test_the_export_folder_is_not_read(self):
        d = tmpdir(self)
        (d / "out").mkdir()
        (d / "out" / "lichess-me.pgn").write_text(PGN_TEXT)
        (d / "mine.pgn").write_text(PGN_TEXT)
        self.assertEqual(pgn.files([str(d)], skip=str(d / "out")), [d / "mine.pgn"])

    def test_time_classes(self):
        self.assertEqual(
            [pgn.time_class(t) for t in ("15+0", "60+0", "300+3", "900+10", "5400+30", "-", "1/86400", "", "x")],
            ["ultraBullet", "bullet", "blitz", "rapid", "classical", "correspondence", "correspondence", "", ""],
        )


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


# A look-back that still holds the fixtures' games, whenever the tests run.
ALWAYS = 36500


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
        lichess.fetch(c, "KnightlyMe", session=s, history_days=ALWAYS)
        floor = c.get("floor:lichess:knightlyme")
        c.set("refetched_ongoing:lichess:knightlyme", None)  # as an older version left it
        lichess.fetch(c, "KnightlyMe", session=s, history_days=ALWAYS)
        self.assertLessEqual(abs(s.requests[1][1]["params"]["since"] - floor), 5000)  # the whole look-back again
        lichess.fetch(c, "KnightlyMe", session=s, history_days=ALWAYS)
        self.assertGreater(s.requests[2][1]["params"]["since"], floor + 5000)  # then incremental

    def test_wider_filters_fetch_the_look_back_again(self):
        c = tmpcache(self)
        body = ("\n".join(self.lines) + "\n").encode()
        s = FakeSession([("/api/games/user/", FakeResponse(200, body))])
        lichess.fetch(c, "KnightlyMe", session=s, history_days=ALWAYS, time_classes=["blitz"], rated_only=True)
        floor = c.get("floor:lichess:knightlyme")
        self.assertFalse(lichess.needs_backfill(c, "KnightlyMe", ALWAYS, ["blitz"], True))
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", ALWAYS, ["blitz", "rapid"], True))  # a new time control
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", ALWAYS, ["blitz"], False))  # casual games too
        self.assertTrue(lichess.needs_backfill(c, "KnightlyMe", ALWAYS, None, True))  # every time control
        lichess.fetch(c, "KnightlyMe", session=s, history_days=ALWAYS, time_classes=["blitz"])
        self.assertNotIn("rated", s.requests[1][1]["params"])
        self.assertLessEqual(abs(s.requests[1][1]["params"]["since"] - floor), 5000)  # the whole look-back again
        self.assertFalse(lichess.needs_backfill(c, "KnightlyMe", ALWAYS, ["blitz"], False))
        lichess.fetch(c, "KnightlyMe", session=s, history_days=ALWAYS, time_classes=["blitz"], rated_only=True)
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


if __name__ == "__main__":
    unittest.main()
