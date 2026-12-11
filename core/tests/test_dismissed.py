import pathlib
import tempfile
import unittest

from knightly import notes
from knightly.cache import SqliteCache
from knightly.supervisor import collection_state

PGN = '[Event "?"]\n\n1. e4 e5 2. Bc4 {[%kr 1]} (2. Nf3) *\n'
KEY = "puzzle:3:abcdef123456"


class DismissedTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cache = SqliteCache(pathlib.Path(self.dir.name) / "c.sqlite")

    def tearDown(self):
        self.cache.close()
        self.dir.cleanup()

    def test_a_dismissed_puzzle_does_not_count_but_keeps_its_position(self):
        _store, known, claimed = collection_state(self.cache, {KEY: PGN}, prune=False)
        self.assertEqual([p.key for p in known], [KEY])
        self.assertTrue(claimed)
        _store, known, claimed_dismissed = collection_state(
            self.cache, {KEY: PGN}, prune=False, dismissed=frozenset({KEY})
        )
        self.assertEqual(known, [])  # not counted toward a game's limit
        self.assertEqual(claimed_dismissed, claimed)  # still never made again

    def test_the_card_positions_are_the_notes_positions(self):
        _store, _known, claimed = collection_state(self.cache, {KEY: PGN}, prune=False)
        self.assertEqual(claimed, set(notes.card_ids(PGN)))


if __name__ == "__main__":
    unittest.main()
