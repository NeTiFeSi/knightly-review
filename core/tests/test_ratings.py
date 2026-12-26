"""Lichess and Chess.com ratings, one read on the other (ratings.py), and the Elo skip rule on either scale."""

from __future__ import annotations

import unittest

from helpers import game_from
from knightly import explore, ratings

CC, LI = ratings.CHESSCOM, ratings.LICHESS


class ConvertTest(unittest.TestCase):
    def test_the_table_rows(self):
        self.assertEqual(ratings.convert(500, CC, LI, "blitz"), 1090)
        self.assertEqual(ratings.convert(2300, CC, LI, "blitz"), 2275)
        self.assertEqual(ratings.convert(1255, CC, LI, "rapid"), 1615)  # Chess.com rapid 1255 is blitz 1000
        self.assertEqual(ratings.convert(920, CC, LI, "bullet"), 1375)
        self.assertEqual(ratings.convert(1690, LI, CC, "classical"), 1255)  # Lichess classical; Chess.com rapid

    def test_near_keeps_the_difference_outside_the_table(self):
        self.assertEqual(ratings.near(1690, LI, CC, "classical"), 1255)
        self.assertLess(ratings.convert(900, LI, CC, "classical"), 0)
        self.assertEqual(ratings.near(900, LI, CC, "classical"), 815 - (1505 - 900))
        self.assertEqual(ratings.near(2500, LI, CC, "classical"), 2430 + (2500 - 2465))
        self.assertEqual(ratings.near(900, LI, LI, "classical"), 900)

    def test_the_gap_shrinks_as_the_rating_grows(self):
        gaps = [ratings.convert(r, CC, LI, "blitz") - r for r in (500, 1000, 1500, 2000)]
        self.assertEqual(gaps, sorted(gaps, reverse=True))

    def test_both_ways_and_between_rows(self):
        for tc in ("bullet", "blitz", "rapid", "classical", "daily", ""):
            for r in (300, 777, 1234.5, 2650, 3200):  # inside the table, between rows, and beyond its ends
                back = ratings.convert(ratings.convert(r, CC, LI, tc), LI, CC, tc)
                self.assertAlmostEqual(back, r, places=6, msg=(tc, r))

    def test_same_site_or_unknown_site(self):
        self.assertEqual(ratings.convert(1500, LI, LI, "blitz"), 1500)
        self.assertEqual(ratings.convert(1500, "pgn", LI, "blitz"), 1500)  # a PGN file reads as Lichess

    def test_pools(self):
        self.assertEqual(ratings.pool(CC, "ultraBullet"), "bullet")
        self.assertEqual(ratings.pool(LI, "classical"), "classical")
        self.assertEqual(ratings.pool(CC, "classical"), "rapid")
        self.assertEqual(ratings.pool(CC, "correspondence"), "rapid")
        self.assertEqual(ratings.pool(LI, ""), "blitz")

    def test_home_site_and_time_class(self):
        games = [
            game_from(["e2e4"], white=True, id=str(i), source=s, time_class=t)
            for i, (s, t) in enumerate([(CC, "rapid"), (CC, "rapid"), (LI, "blitz"), ("pgn", "")])
        ]
        self.assertEqual(ratings.home_site(games), CC)
        self.assertEqual(ratings.home_site(games[2:]), LI)
        self.assertEqual(ratings.home_site([]), LI)
        self.assertEqual(ratings.main_time_class(games), "rapid")
        self.assertEqual(ratings.site_of("", games), CC)
        self.assertEqual(ratings.site_of(LI, games), LI)
        self.assertAlmostEqual(ratings.of_game(1615, games[0]), 1255)


class Card(unittest.TestCase):
    def test_as_the_card_converts_them(self):
        """The same numbers as in card/test/ratings.test.ts."""
        for white, black, control, found in (
            ("1212", "1133", "1800+0", (1585, 1527)),
            ("1212", "1133", "300+3", (1563, 1513)),
            ("1212", "1133", "60+0", (1600, 1541)),
            ("300", "2900", "600+0", (889, 3367)),
            ("1212", "1133", "480+0", (1563, 1513)),
            ("1212", "1133", "", (1585, 1527)),
            ("1212", "?", "1800+0", (1585, 1585)),
            ("", "?", "1800+0", (1500, 1500)),
        ):
            headers = {"WhiteElo": white, "BlackElo": black, "TimeControl": control}
            played = explore.time_class(headers, CC)
            self.assertEqual(tuple(explore.game_ratings(headers, CC, played).values()), found, control)


if __name__ == "__main__":
    unittest.main()
