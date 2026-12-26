"""Your games by position, as the cards ask for them."""

from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ADDON = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON))
HAVE_BUILD = (ADDON / "knightly_review" / "vendor" / "knightly").is_dir()
try:
    import aqt  # noqa: F401

    HAVE_AQT = True
except ImportError:
    HAVE_AQT = False


@unittest.skipUnless(HAVE_BUILD and HAVE_AQT, "needs build.py --dev and aqt")
class GamesTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import games
        from knightly_review.vendor.knightly.options import Account, Options

        self.games = games
        folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.opts = Options(accounts=[Account("lichess", "me")], pgn_dir=str(folder))
        for target, name, new in ((games, "_index", None), (games.settings, "CACHE_PATH", folder / "cache.sqlite")):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_index_is_brought_up_to_date_when_the_day_changes(self):
        for days, updates in ((30, 2), (0, 1)):
            self.opts.history_days = days
            with (
                mock.patch.object(self.games.database, "update") as update,
                mock.patch.object(self.games.time, "strftime", side_effect=["2026-12-20", "2026-12-20", "2026-12-21"]),
            ):
                for _ in range(3):
                    self.games.index(self.opts)
            self.assertEqual(update.call_count, updates)

    def test_other_filters_make_another_index(self):
        first = self.games.index(self.opts)
        self.assertIs(self.games.index(self.opts), first)
        self.opts.rated_only = not self.opts.rated_only
        self.assertIsNot(self.games.index(self.opts), first)


if __name__ == "__main__":
    unittest.main()
