"""When the add-on counts as set up."""

from __future__ import annotations

import pathlib
import sys
import unittest

ADDON = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON))
HAVE_BUILD = (ADDON / "knightly_review" / "vendor" / "knightly").is_dir()


@unittest.skipUnless(HAVE_BUILD, "needs build.py --dev")
class ConfiguredTest(unittest.TestCase):
    def test_needs_an_account_stockfish_and_maia(self):
        from knightly_review.settings import configured

        me = [{"source": "lichess", "name": "me"}]
        self.assertTrue(configured({"accounts": me, "stockfish_path": "sf", "maia_model": "m"}))
        self.assertFalse(configured({"accounts": [], "stockfish_path": "sf", "maia_model": "m"}))
        self.assertFalse(configured({"accounts": me, "maia_model": "m"}))
        self.assertFalse(configured({"accounts": me, "stockfish_path": "sf"}))


if __name__ == "__main__":
    unittest.main()
