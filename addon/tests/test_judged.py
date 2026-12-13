"""The judged lines' merge (#138): pure, needs no Anki."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from knightly_review import judged


class JudgedTest(unittest.TestCase):
    def test_a_bad_field_reads_as_empty(self):
        self.assertEqual(judged.parse(None), {})
        self.assertEqual(judged.parse("not json"), {})
        self.assertEqual(judged.parse("[1, 2]"), {})

    def test_a_new_line_is_added_with_its_count(self):
        new = {"k": {"d2d4 c7c5": {"moves": ["d2d4", "c7c5"], "score": 48.0, "count": 1}}}
        out = judged.merge({}, new)
        self.assertEqual(out["k"]["d2d4 c7c5"]["count"], 1)

    def test_the_larger_count_wins_and_the_stored_line_keeps_its_moves(self):
        stored = {"k": {"d2d4": {"moves": ["d2d4"], "score": 50.0, "count": 5}}}
        new = {"k": {"d2d4": {"moves": ["d2d4"], "score": 40.0, "count": 3}}}
        out = judged.merge(stored, new)
        self.assertEqual(out["k"]["d2d4"], {"moves": ["d2d4"], "score": 50.0, "count": 5})

    def test_merging_does_not_change_the_stored_dict(self):
        stored = {"k": {"d2d4": {"moves": ["d2d4"], "score": 50.0, "count": 1}}}
        judged.merge(stored, {"k": {"d2d4": {"moves": ["d2d4"], "score": 50.0, "count": 9}}})
        self.assertEqual(stored["k"]["d2d4"]["count"], 1)

    def test_round_trip(self):
        lines = {"k": {"e2e4": {"moves": ["e2e4"], "score": 51.5, "count": 2}}}
        self.assertEqual(judged.parse(judged.dumps(lines)), lines)


if __name__ == "__main__":
    unittest.main()
