"""Downloading games from Lichess and Chess.com, against fake responses."""

from __future__ import annotations

import json
import threading

import pytest
from helpers import FIXTURES, FakeResponse, FakeSession
from knightly import http, sources
from knightly.sources import chesscom, lichess, pgn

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


# PGN files.


def test_games_are_read_once_and_skipped_when_not_from_the_start(cache, tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "games.PGN").write_text(PGN_TEXT)
    (tmp_path / "in" / "notes.txt").write_text("not a pgn")
    assert pgn.fetch(cache, [str(tmp_path / "in")]) == 2
    assert pgn.fetch(cache, [str(tmp_path / "in")]) == 0  # unchanged: not read again
    games = {g.white: g for g in cache.games_from("pgn")}
    club, master = games["Somebody"], games["Carlsen, Magnus"]
    assert (club.time_class, master.time_class) == ("rapid", "blitz")
    assert club.end_ts == 1709251200  # 2024-03-01: an unknown day counts as the first
    assert master.end_ts == 1735813230
    assert (master.url, master.rated, club.url) == ("https://lichess.org/abcdefgh", True, "")
    # The same game in another file is stored once.
    (tmp_path / "copy.pgn").write_text(PGN_TEXT)
    assert pgn.fetch(cache, [str(tmp_path / "in"), str(tmp_path / "copy.pgn")]) == 0


def test_the_export_folder_is_not_read(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "lichess-me.pgn").write_text(PGN_TEXT)
    (tmp_path / "mine.pgn").write_text(PGN_TEXT)
    assert pgn.files([str(tmp_path)], skip=str(tmp_path / "out")) == [tmp_path / "mine.pgn"]


@pytest.mark.parametrize(
    ("control", "name"),
    [
        ("15+0", "ultraBullet"),
        ("60+0", "bullet"),
        ("300+3", "blitz"),
        ("900+10", "rapid"),
        ("5400+30", "classical"),
        ("-", "correspondence"),
        ("1/86400", "correspondence"),
        ("", ""),
        ("x", ""),
    ],
)
def test_time_classes(control, name):
    assert pgn.time_class(control) == name


# HTTP.


def test_waits_on_429_then_succeeds():
    s = FakeSession([("x", [FakeResponse(429, headers={"Retry-After": "0"}), FakeResponse(200, b"ok")])])
    waits = []
    r = http.get(s, "https://x", on_wait=waits.append)
    assert r.status_code == 200
    assert waits == [0.0]


def test_gives_up():
    s = FakeSession([("x", FakeResponse(429, headers={"Retry-After": "0"}))])
    with pytest.raises(http.RateLimited):
        http.get(s, "https://x", retries=1)


def test_cancel_during_wait():
    s = FakeSession([("x", FakeResponse(429))])
    ev = threading.Event()
    ev.set()
    with pytest.raises(http.Cancelled):
        http.get(s, "https://x", cancel=ev)


# Lichess.

LINES = (FIXTURES / "lichess_games.ndjson").read_text().splitlines()
BODY = ("\n".join(LINES) + "\n").encode()
# A look-back that still holds the fixtures' games, whenever the tests run.
ALWAYS = 36500


def test_parse():
    g = lichess.parse_game(json.loads(LINES[0]), "knightlyme")
    assert (g.source, g.id) == ("lichess", "game0000")
    assert not g.user_is_white
    assert g.url.endswith("/black")
    assert g.result == "0-1"
    assert g.moves[:2] == ["e2e4", "c7c5"]
    assert lichess.parse_game(json.loads(LINES[0]), "someoneelse") is None
    assert lichess.parse_game({**json.loads(LINES[0]), "variant": "chess960"}, "knightlyme") is None


def test_fetch_is_incremental(cache):
    s = FakeSession([("/api/games/user/", FakeResponse(200, BODY))])
    assert lichess.fetch(cache, "KnightlyMe", session=s, time_classes=["blitz", "rapid"]) == 2
    params = s.requests[0][1]["params"]
    assert params["perfType"] == "blitz,rapid"
    assert "evals" not in params  # Lichess's evals have no WDL; the local engine does all analysis
    newest = max(json.loads(line)["createdAt"] for line in LINES)
    assert cache.get("cursor:lichess:knightlyme") == newest + 1
    assert lichess.fetch(cache, "KnightlyMe", session=s, time_classes=["blitz", "rapid"]) == 0  # stored
    assert s.requests[1][1]["params"]["since"] == newest + 1


def test_game_still_being_played_is_fetched_once_it_ends(cache):
    older, newer = sorted((json.loads(line) for line in LINES), key=lambda d: d["createdAt"])
    playing = {**older, "status": "started"}
    gone = {**playing, "id": "gone0000", "createdAt": older["createdAt"] - 1}
    first = "".join(json.dumps(d) + "\n" for d in (gone, playing, newer)).encode()
    stream = [FakeResponse(200, first), FakeResponse(200, b""), FakeResponse(200, b"")]
    by_id = [
        FakeResponse(200, (json.dumps(playing) + "\n").encode()),  # still going on; "gone0000" not listed
        FakeResponse(200, (json.dumps(older) + "\n").encode()),  # it ended
    ]
    s = FakeSession([("/api/games/user/", stream), ("/api/games/export/_ids", by_id)])
    assert lichess.fetch(cache, "KnightlyMe", session=s) == 1  # only the finished one
    assert s.requests[0][1]["params"]["ongoing"] == "true"
    assert cache.get("cursor:lichess:knightlyme") == newer["createdAt"] + 1  # the cursor moves on
    assert cache.get("ongoing:lichess:knightlyme") == sorted(["gone0000", older["id"]])
    assert len(s.requests) == 1  # nothing to look up yet: they were just listed
    assert lichess.fetch(cache, "KnightlyMe", session=s) == 0
    assert s.requests[1][1]["params"]["since"] == newer["createdAt"] + 1
    assert "_ids" in s.requests[2][0]
    assert s.requests[2][1]["data"] == ",".join(sorted(["gone0000", older["id"]]))
    assert cache.get("ongoing:lichess:knightlyme") == [older["id"]]  # the deleted game is dropped
    assert lichess.fetch(cache, "KnightlyMe", session=s) == 1  # it ended: stored now
    assert s.requests[4][1]["data"] == older["id"]
    assert cache.get("ongoing:lichess:knightlyme") == []
    assert {g.id for g in cache.games("lichess", "KnightlyMe")} == {older["id"], newer["id"]}


def test_time_classes_lichess_does_not_have_change_nothing_there(cache):
    s = FakeSession([("/api/games/user/", FakeResponse(200, b""))])
    lichess.fetch(cache, "KnightlyMe", session=s, time_classes=["blitz"])
    assert not lichess.needs_backfill(cache, "KnightlyMe", 90, ["blitz", "daily"])
    assert lichess.needs_backfill(cache, "KnightlyMe", 90, ["blitz", "bullet"])


def test_cursor_from_an_older_version_is_fetched_again_once(cache):
    s = FakeSession([("/api/games/user/", FakeResponse(200, BODY))])
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=ALWAYS)
    floor = cache.get("floor:lichess:knightlyme")
    cache.set("refetched_ongoing:lichess:knightlyme", None)  # as an older version left it
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=ALWAYS)
    assert abs(s.requests[1][1]["params"]["since"] - floor) <= 5000  # the whole look-back again
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=ALWAYS)
    assert s.requests[2][1]["params"]["since"] > floor + 5000  # then incremental


def test_wider_filters_fetch_the_look_back_again(cache):
    s = FakeSession([("/api/games/user/", FakeResponse(200, BODY))])
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=ALWAYS, time_classes=["blitz"], rated_only=True)
    floor = cache.get("floor:lichess:knightlyme")
    assert not lichess.needs_backfill(cache, "KnightlyMe", ALWAYS, ["blitz"], True)
    assert lichess.needs_backfill(cache, "KnightlyMe", ALWAYS, ["blitz", "rapid"], True)  # a new time control
    assert lichess.needs_backfill(cache, "KnightlyMe", ALWAYS, ["blitz"], False)  # casual games too
    assert lichess.needs_backfill(cache, "KnightlyMe", ALWAYS, None, True)  # every time control
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=ALWAYS, time_classes=["blitz"])
    assert "rated" not in s.requests[1][1]["params"]
    assert abs(s.requests[1][1]["params"]["since"] - floor) <= 5000  # the whole look-back again
    assert not lichess.needs_backfill(cache, "KnightlyMe", ALWAYS, ["blitz"], False)
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=ALWAYS, time_classes=["blitz"], rated_only=True)
    assert s.requests[2][1]["params"]["since"] > floor + 5000  # narrower: incremental


def test_all_time_and_growing_look_back(cache):
    s = FakeSession([("/api/games/user/", FakeResponse(200, BODY))])
    assert lichess.needs_backfill(cache, "KnightlyMe", 90)  # nothing fetched yet
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=30)
    assert s.requests[0][1]["params"]["since"] > 0
    assert "max" not in s.requests[0][1]["params"]
    assert not lichess.needs_backfill(cache, "KnightlyMe", 30)
    assert not lichess.needs_backfill(cache, "KnightlyMe", 10)
    assert lichess.needs_backfill(cache, "KnightlyMe", 0)
    # All time: starts over from the very beginning, then is incremental again.
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=0)
    assert s.requests[1][1]["params"]["since"] == 0
    assert not lichess.needs_backfill(cache, "KnightlyMe", -1)
    lichess.fetch(cache, "KnightlyMe", session=s, history_days=0)
    assert s.requests[2][1]["params"]["since"] > 0


# Chess.com.


def test_parse_and_fetch_with_etag(cache):
    month = json.loads((FIXTURES / "chesscom_2026_10.json").read_text())
    g = chesscom.parse_game(month["games"][0], "knightlyme")
    assert (g.source, g.time_class, g.user_is_white) == ("chesscom", "correspondence", False)
    assert chesscom.parse_game(month["games"][1], "knightlyme") is None  # chess960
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
    assert chesscom.fetch(cache, "KnightlyMe", session=s, history_days=60, now=now) == 2
    assert chesscom.fetch(cache, "KnightlyMe", session=s, history_days=60, now=now) == 0
    oct_reqs = [kw for url, kw in s.requests if url.endswith("2026/10")]
    assert oct_reqs[1]["headers"]["If-None-Match"] == 'W/"abc"'
    assert sum(url.endswith("2026/09") for url, _ in s.requests) == 1  # finished month: once


def test_wider_filters_fetch_every_month_again(cache):
    month = json.loads((FIXTURES / "chesscom_2026_10.json").read_text())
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
    assert chesscom.fetch(cache, "KnightlyMe", session=s, history_days=60, time_classes=["blitz"], now=now) == 0
    assert chesscom.needs_backfill(cache, "KnightlyMe", 60, ["blitz", "correspondence"], now=now)
    assert not chesscom.needs_backfill(cache, "KnightlyMe", 60, ["blitz"], now=now)
    cache.put_http(base + "2019/03", 'W/"old"', None)  # a month before the look-back, fetched long ago
    s.requests.clear()
    assert chesscom.fetch(cache, "KnightlyMe", session=s, history_days=60, time_classes=None, now=now) == 2
    assert cache.get_http(base + "2019/03") == (None, None)  # a longer look-back would fetch it again
    assert months() == [("2026/09", {}), ("2026/10", {})]  # September again; no 304 for October
    assert not chesscom.needs_backfill(cache, "KnightlyMe", 60, None, now=now)


def test_all_time_backfill(cache):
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
    chesscom.fetch(cache, "KnightlyMe", session=s, history_days=30, now=now)
    assert months() == ["2026/09", "2026/10"]
    assert not chesscom.needs_backfill(cache, "KnightlyMe", 30, now=now)
    assert chesscom.needs_backfill(cache, "KnightlyMe", 0, now=now)
    s.requests.clear()
    chesscom.fetch(cache, "KnightlyMe", session=s, history_days=0, now=now)
    assert months() == ["2019/03", "2026/10"]  # September is done; October is current
    assert not chesscom.needs_backfill(cache, "KnightlyMe", 0, now=now)


def test_cooldown(cache):
    assert sources.due(cache, "chesscom", "u", now=1000)
    sources.mark_fetched(cache, "chesscom", "u", now=1000)
    assert not sources.due(cache, "chesscom", "u", now=1000 + 3600)
    assert sources.due(cache, "chesscom", "u", now=1000 + 3 * 3600)
