"""Lichess and Chess.com ratings, one read on the other (ratings.py)."""

from __future__ import annotations

import pytest
from helpers import game_from
from knightly import explore, ratings

CC, LI = ratings.CHESSCOM, ratings.LICHESS


def test_the_table_rows():
    assert ratings.convert(500, CC, LI, "blitz") == 1090
    assert ratings.convert(2300, CC, LI, "blitz") == 2275
    assert ratings.convert(1255, CC, LI, "rapid") == 1615  # Chess.com rapid 1255 is blitz 1000
    assert ratings.convert(920, CC, LI, "bullet") == 1375
    assert ratings.convert(1690, LI, CC, "classical") == 1255  # Lichess classical; Chess.com rapid


def test_near_keeps_the_difference_outside_the_table():
    assert ratings.near(1690, LI, CC, "classical") == 1255
    assert ratings.convert(900, LI, CC, "classical") < 0
    assert ratings.near(900, LI, CC, "classical") == 815 - (1505 - 900)
    assert ratings.near(2500, LI, CC, "classical") == 2430 + (2500 - 2465)
    assert ratings.near(900, LI, LI, "classical") == 900


def test_the_gap_shrinks_as_the_rating_grows():
    gaps = [ratings.convert(r, CC, LI, "blitz") - r for r in (500, 1000, 1500, 2000)]
    assert gaps == sorted(gaps, reverse=True)


@pytest.mark.parametrize("tc", ["bullet", "blitz", "rapid", "classical", "daily", ""])
@pytest.mark.parametrize("r", [300, 777, 1234.5, 2650, 3200])  # inside the table, between rows, and beyond its ends
def test_both_ways_and_between_rows(r, tc):
    back = ratings.convert(ratings.convert(r, CC, LI, tc), LI, CC, tc)
    assert back == pytest.approx(r, abs=1e-6)


def test_same_site_or_unknown_site():
    assert ratings.convert(1500, LI, LI, "blitz") == 1500
    assert ratings.convert(1500, "pgn", LI, "blitz") == 1500  # a PGN file reads as Lichess


def test_pools():
    assert ratings.pool(CC, "ultraBullet") == "bullet"
    assert ratings.pool(LI, "classical") == "classical"
    assert ratings.pool(CC, "classical") == "rapid"
    assert ratings.pool(CC, "correspondence") == "rapid"
    assert ratings.pool(LI, "") == "blitz"


def test_of_a_game():
    game = game_from(["e2e4"], white=True, source=CC, time_class="rapid")
    assert ratings.of_game(1615, game) == pytest.approx(1255, abs=1e-7)


@pytest.mark.parametrize(
    ("white", "black", "control", "found"),
    [
        ("1212", "1133", "1800+0", (1585, 1527)),
        ("1212", "1133", "300+3", (1563, 1513)),
        ("1212", "1133", "60+0", (1600, 1541)),
        ("300", "2900", "600+0", (889, 3367)),
        ("1212", "1133", "480+0", (1563, 1513)),
        ("1212", "1133", "", (1585, 1527)),
        ("1212", "?", "1800+0", (1585, 1585)),
        ("", "?", "1800+0", (1500, 1500)),
    ],
)
def test_as_the_card_converts_them(white, black, control, found):
    """The same numbers as in card/test/ratings.test.ts."""
    headers = {"WhiteElo": white, "BlackElo": black, "TimeControl": control}
    played = explore.time_class(headers, CC)
    assert tuple(explore.game_ratings(headers, CC, played).values()) == found
