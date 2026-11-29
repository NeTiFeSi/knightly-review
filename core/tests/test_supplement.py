import time
import unittest
from unittest import mock

from helpers import scholar_game
from knightly.config import Config
from knightly.stages import extract
from test_core import CFG, seed

PREFIX = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "d2d3", "d7d6"]  # games of different lengths differ


class SupplementTest(unittest.TestCase):
    def setUp(self):
        now = int(time.time())
        self.c = seed(
            self,
            [
                scholar_game(
                    moves=PREFIX[:4],
                    user_is_white=True,
                    id="m1",
                    url="u1",
                    white="KnightlyMe",
                    black="Newer",
                    end_ts=now - 100,
                ),
                scholar_game(
                    moves=PREFIX[:3],
                    user_is_white=True,
                    id="m2",
                    url="u2",
                    white="KnightlyMe",
                    black="Older",
                    end_ts=now - 900,
                ),
            ],
        )
        self.cfg = Config.from_dict(
            {
                **CFG,
                "accounts": [{"source": "lichess", "name": "KnightlyMe"}],
                "small_base": "supplement",
                "min_games": 3,
                "supplement_per_opponent": 2,
            }
        )

    def fake_fetch(self, cache, name, **kw):
        """Stores `max_games` games of `name`, of lengths nobody else has."""
        n = kw["max_games"]
        games = [
            scholar_game(
                moves=PREFIX[: 2 + j],
                user_is_white=True,
                id=f"{name}-{j}",
                url=f"{name}-{j}",
                white=name,
                black="Someone",
                end_ts=int(time.time()) - 1000 - j,
            )
            for j in range(n)
        ]
        cache.put_games(games, name)
        self.fetched.append(name)
        return n

    def test_opponents_newest_first_and_never_your_own_account(self):
        self.assertEqual(extract.opponents(self.cfg, self.c), [("lichess", "Newer"), ("lichess", "Older")])

    def test_they_are_fetched_until_the_spread_has_enough_games(self):
        self.fetched = []
        with mock.patch("knightly.sources.lichess.fetch", side_effect=lambda c, n, **kw: self.fake_fetch(c, n, **kw)):
            new = extract.supplement(self.cfg, self.c, message=lambda m: None)
        # 2 yours + 2 of Newer = 4 ≥ 3: Older is not fetched
        self.assertEqual(self.fetched, ["Newer"])
        self.assertEqual(new, 2)
        self.assertEqual(len(extract.base_games(self.cfg, self.c)), 4)

    def test_opponents_games_are_no_candidates_source(self):
        self.fetched = []
        with mock.patch("knightly.sources.lichess.fetch", side_effect=lambda c, n, **kw: self.fake_fetch(c, n, **kw)):
            extract.supplement(self.cfg, self.c, message=lambda m: None)
        # the games of your candidates stay yours: the opponents' are not in games_of
        self.assertEqual(sorted(g.id for g in extract.games_of(self.cfg, self.c)), ["m1", "m2"])

    def test_off_unless_small_base_is_supplement(self):
        self.cfg.select.small_base = "mine"
        self.assertEqual(len(extract.base_games(self.cfg, self.c)), 2)

    def test_an_opponent_is_fetched_once(self):
        self.fetched = []
        with mock.patch("knightly.sources.lichess.fetch", side_effect=lambda c, n, **kw: self.fake_fetch(c, n, **kw)):
            extract.supplement(self.cfg, self.c, message=lambda m: None)
            self.cfg.select.min_games = 99  # still short: the next run asks again, but not for Newer
            extract.supplement(self.cfg, self.c, message=lambda m: None)
        self.assertEqual(self.fetched, ["Newer", "Older"])


if __name__ == "__main__":
    unittest.main()
