import unittest

from knightly.engine import hash as sizing


class Find(unittest.TestCase):
    def find(self, needed_mb):
        """An engine whose searches fill `needed_mb` of hash."""
        return sizing.find(lambda mb: min(1000, round(1000 * needed_mb / mb)))

    def test_grows_when_the_hash_is_too_full(self):
        self.assertTrue(55 <= 100 * 70 / self.find(70) <= 75)

    def test_shrinks_when_the_hash_is_mostly_empty(self):
        size = self.find(3)
        self.assertLess(size, sizing.START_MB)
        self.assertTrue(50 <= 100 * 3 / size <= 80)

    def test_keeps_a_size_that_is_right(self):
        self.assertEqual(self.find(11), sizing.START_MB)

    def test_an_engine_that_reports_nothing_gets_the_smallest_tried(self):
        self.assertEqual(sizing.find(lambda mb: 0), 1)


if __name__ == "__main__":
    unittest.main()
