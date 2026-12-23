"""The live analysis and the game database behind the back of a card, with stand-ins for the engines and Anki."""

from __future__ import annotations

import pathlib
import sys
import tempfile
import threading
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
class ExpandTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import engine, expand
        from knightly_review.vendor.knightly.options import Account, Options

        self.expand = expand
        folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.opts = Options(accounts=[Account("lichess", "me")], pgn_dir=str(folder), stockfish_path="sf")
        self.shared = engine.SharedEngine()
        self.open_engine = mock.Mock()
        for target, name, new in (
            (expand, "shared", self.shared),
            (expand, "_index", None),
            (expand.walk, "open_maia", lambda _: mock.Mock()),
            (expand.walk, "open_engine", self.open_engine),
            (expand.settings, "USER_FILES", folder),
            (expand.settings, "CACHE_PATH", folder / "cache.sqlite"),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def live(self, analyse):
        with mock.patch.object(self.expand.Live, "_analyse", analyse):
            live = self.expand.Live(self.opts, {}, True, mock.Mock(), mock.Mock(), mock.Mock())
        live._analyse = analyse.__get__(live)
        self.addCleanup(live.close)
        return live

    def test_held_analysis_leaves_the_engine_and_comes_back(self):
        started = threading.Semaphore(0)

        def analyse(live, _engine, _maia, _cache, generation, *_):
            started.release()
            while live._current(generation):
                threading.Event().wait(0.005)

        live = self.live(analyse)
        live.look("board", [])
        self.assertTrue(started.acquire(timeout=5))
        live.hold(True)
        with self.shared.use(self.opts):
            pass
        self.assertFalse(started.acquire(timeout=0.2))
        live.hold(False)
        self.assertTrue(started.acquire(timeout=5))

    def test_live_analysis_closed_while_it_waits_opens_no_engine(self):
        live = self.live(lambda *_: None)
        with self.shared._turn(None):
            live.look("board", [])
            while live._target is not None:
                threading.Event().wait(0.005)
            live.close()
        with self.shared._turn(lambda: None):
            pass
        for thread in threading.enumerate():
            if thread.name == "knightly-live":
                thread.join(5)
        self.open_engine.assert_not_called()

    def test_a_dead_engine_does_not_stop_who_asks_for_the_next(self):
        live = self.live(lambda *_: None)
        live._search = mock.Mock()
        live._search.stop.side_effect = RuntimeError("engine event loop dead")
        for ask in (live._interrupt, live.pause, lambda: live.look("board", []), live.close):
            ask()
        self.assertEqual(live._search.stop.call_count, 4)

    def test_the_index_is_brought_up_to_date_when_the_day_changes(self):
        for days, updates in ((30, 2), (0, 1)):
            self.opts.history_days = days
            with (
                mock.patch.object(self.expand.database, "update") as update,
                mock.patch.object(self.expand.time, "strftime", side_effect=["2026-12-20", "2026-12-20", "2026-12-21"]),
            ):
                for _ in range(3):
                    self.expand._database(self.opts)
            self.assertEqual(update.call_count, updates)

    def test_other_filters_make_another_index(self):
        first = self.expand._database(self.opts)
        self.assertIs(self.expand._database(self.opts), first)
        self.opts.rated_only = not self.opts.rated_only
        self.assertIsNot(self.expand._database(self.opts), first)


GAME = """[Event "Rated blitz"]
[White "Me"]
[Black "Them"]
[Result "0-1"]

1. f3 $2 { Loses 12%. } ( 1. e4 $1 ) e5 2. g4 $4 ( 2. Nc3 $1 ) Qh4# 0-1
"""


@unittest.skipUnless(HAVE_BUILD and HAVE_AQT, "needs build.py --dev and aqt")
class HoldsTest(unittest.TestCase):
    """A mistake that the live search finds to hold, on a real collection."""

    def setUp(self):
        from anki.collection import Collection
        from knightly_review import collection, expand
        from knightly_review.vendor.knightly.options import Account, Options

        self.expand = expand
        folder = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        games = folder / "games"
        games.mkdir()
        self.file = games / "2026-12-01 Me - Them [lichess-abc].pgn"
        self.file.write_text(GAME)
        self.col = Collection(str(folder / "collection.anki2"))
        self.addCleanup(self.col.close)
        card_dir = folder / "card"
        card_dir.mkdir()
        for name in (collection.BUNDLE, "front.html", "back.html", "style.css"):
            (card_dir / name).write_text("{{cloze:Cards}} {{PGN}}" if name.endswith(".html") else name)
        collection.sync(self.col, games, ["me"], "Games", card_dir)
        (nid,) = self.col.find_notes("")
        self.note = self.col.get_note(nid)
        self.mw = mock.Mock(col=self.col)
        for target, name, new in ((expand, "mw", self.mw), (expand, "tooltip", mock.Mock())):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)
        self.session = session = object.__new__(expand.Session)
        session.opts = Options(accounts=[Account("lichess", "me")], pgn_dir=str(games))
        session.nid, session.key, session.file, session.gone = nid, "lichess-abc", self.file, False
        session.game = expand._read(GAME)

    def hold(self, ply, on_screen):
        """The live search clears the move at `ply` while the card of the mistake at `on_screen` is shown."""
        card = next(c for c in self.note.cards() if c.ord + 1 == on_screen)
        card.load = mock.Mock()
        self.mw.reviewer.card = card
        move = list(self.session.game.mainline())[ply - 1]
        move.nags = {1}
        self.session._clear([move], 22)
        return move

    def test_the_card_on_screen_goes_and_the_review_moves_on(self):
        self.hold(3, on_screen=3)
        self.mw.reviewer.nextCard.assert_called_once()
        self.assertIsNone(self.mw.reviewer.card)  # not kept as the previous card
        self.assertEqual([c.ord + 1 for c in self.col.get_note(self.note.id).cards()], [1])
        self.assertIn("2. g4 $1", self.file.read_text())
        self.assertIn("( 2. Nc3 $1 )", self.file.read_text())

    def test_another_card_of_the_game_goes_quietly(self):
        self.hold(1, on_screen=3)
        self.mw.reviewer.nextCard.assert_not_called()
        self.mw.reviewer.card.load.assert_called_once()
        self.assertEqual([c.ord + 1 for c in self.col.get_note(self.note.id).cards()], [3])

    def test_only_the_mark_is_saved_not_what_was_added_on_the_card(self):
        f3 = self.session.game.variations[0]
        f3.add_variation(f3.board().parse_san("d5"))
        self.hold(1, on_screen=1)
        self.assertNotIn("d5", self.file.read_text())

    def test_a_mark_the_saved_game_does_not_have_takes_no_card(self):
        self.file.write_text(GAME.replace("2. g4 $4", "2. g4"))  # changed under the session
        self.hold(3, on_screen=3)
        self.mw.reviewer.nextCard.assert_not_called()
        self.assertEqual(len(self.col.get_note(self.note.id).cards()), 2)

    def test_an_opponents_move_changes_the_game_without_an_undo_step(self):
        self.file.write_text(GAME.replace("Qh4#", "Qh4# $2"))
        self.session.game = self.expand._read(self.file.read_text())
        undo = self.col.undo_status().undo
        self.hold(4, on_screen=1)
        self.assertNotIn("Qh4# $2", self.file.read_text())
        self.assertEqual(len(self.col.get_note(self.note.id).cards()), 2)
        self.assertEqual(self.col.undo_status().undo, undo)

    def test_without_a_note_or_a_file_nothing_is_offered_to_save(self):
        self.session.file = None
        self.session.game = self.expand._read(self.expand._field_text(self.note["PGN"]))
        self.hold(1, on_screen=1)
        self.hold(3, on_screen=3)
        self.session.dirty = True
        for name in ("grower", "live", "judge"):
            setattr(self.session, name, mock.Mock())
        with (
            mock.patch.object(self.expand, "_session", self.session),
            mock.patch.object(self.expand, "askUser") as ask,
        ):
            self.expand._leave()
        ask.assert_not_called()

    def test_the_last_card_takes_the_note_and_saving_still_writes_the_file(self):
        self.hold(1, on_screen=1)
        self.hold(3, on_screen=3)  # the second card was not removed with the first
        self.assertEqual(self.col.find_notes(""), [])
        self.session.dirty = True
        self.session.save()
        self.assertIn("2. g4 $1", self.file.read_text())


if __name__ == "__main__":
    unittest.main()
