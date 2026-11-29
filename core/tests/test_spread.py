import unittest

from helpers import game_from
from knightly import spread
from knightly.thresholds import compute


class FakeCache:
    def __init__(self):
        self.d = {}

    def get(self, key, default=None):
        return self.d.get(key, default)

    def set(self, key, value):
        self.d[key] = value


class SpreadTest(unittest.TestCase):
    def test_a_copy_of_a_game_counts_once(self):
        a = game_from(["e2e4", "e7e5"], white=True, id="a")
        copy = game_from(["e2e4", "e7e5"], white=True, id="copy", source="pgn")
        other = game_from(["d2d4", "d7d5"], white=True, id="b")
        self.assertEqual([g.id for g in spread.distinct([a, copy, other])], ["a", "b"])

    def test_the_thresholds_are_saved_and_read_back(self):
        cache = FakeCache()
        t = compute([(4, float(i), False) for i in range(12)], k=1.0, floor=1.0, tail_from=60)
        spread.save(cache, t)
        back = spread.load(cache)
        self.assertEqual(back, t)
        self.assertIsNone(spread.load(FakeCache()))


if __name__ == "__main__":
    unittest.main()
