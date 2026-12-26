"""The game behind the back of a card, on a real collection, with stand-ins for the engines."""

from __future__ import annotations

import concurrent.futures
import contextlib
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
        from knightly_review import collection, expand, session
        from knightly_review.vendor.knightly.options import Account, Options

        self.expand, self.module = expand, session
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
        for target, name, new in ((expand, "mw", self.mw), (session, "mw", self.mw), (session, "tooltip", mock.Mock())):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)
        self.session = made = object.__new__(session.Session)
        made.opts = Options(accounts=[Account("lichess", "me")], pgn_dir=str(games))
        made.nid, made.key, made.file, made.busy, made.closed = nid, "lichess-abc", self.file, False, False
        made.game = session.parse(GAME)

        made.dirty, made.told = False, False
        made.adding, made.waiting, made.written, made.source = "", [], [], "lichess"
        made.held = session.explore.Held(made.game, 12)
        for name in ("grower", "live", "judge"):
            setattr(made, name, mock.Mock())

    def ask(self, opts, **request):
        self.mw.reviewer.state = "answer"
        self.mw.reviewer.card = self.note.cards()[0]
        with (
            mock.patch.object(self.expand, "_ours", return_value=True),
            mock.patch.object(self.expand.settings, "options", return_value=opts),
            mock.patch.object(self.expand, "send") as send,
            mock.patch.object(self.module, "send", send),
        ):
            self.expand._handle(request)
        return send.call_args.args[0] if send.called else None

    def test_a_comment_needs_no_engine(self):
        nothing = type(self.session.opts)(pgn_dir=self.session.opts.pgn_dir)
        with mock.patch.object(self.expand, "_session", None):
            self.assertEqual(self.ask(nothing, op="open", path=[])["type"], "error")
            self.assertIsNone(self.expand._session)
            self.assertTrue(self.ask(nothing, op="comment", path=["f2f3"], text="Too slow")["dirty"])
            session = self.expand._session
            self.addCleanup(session.live.close)
            self.addCleanup(session.judge.close)
            self.ask(nothing, op="save")
        self.assertIn("Too slow", self.file.read_text())

    @contextlib.contextmanager
    def adding(self, fails=()):
        """Adds run when told to. Gives `finish`, what was done and what was sent."""
        jobs, done, sent = [], [], []
        self.mw.taskman.run_in_background = lambda work, then, **_: jobs.append((work, then))
        self.session.grower.cancel = threading.Event()
        self.session.grower.stop.side_effect = self.session.grower.cancel.set
        self.session.path = ["f2f3"]

        def expand(_game, _source, path, action, move, _opts, _grower, cancel):
            if cancel.is_set():
                raise self.module.http.Cancelled()
            if action in fails:
                raise RuntimeError("engine process died")
            done.append((action, path))
            return [*path, move]

        def finish():
            work, then = jobs.pop(0)
            future = concurrent.futures.Future()
            try:
                future.set_result(work())
            except (self.module.http.Cancelled, RuntimeError) as e:
                future.set_exception(e)
            then(future)
            return bool(jobs)

        with (
            mock.patch.object(self.expand, "_session", self.session),
            mock.patch.object(self.module.explore, "expand", expand),
            mock.patch.object(self.module, "send", sent.append),
        ):
            yield finish, done, sent

    def test_adding_by_itself_loses_no_comment_and_gives_way_to_a_move(self):
        session = self.session
        with self.adding() as (finish, done, sent):
            session.add(["f2f3"], "auto", "")
            session.comment(["f2f3"], "Too slow")
            self.assertTrue(session.dirty)
            self.assertIn("Too slow", str(session.game))  # leaving or saving now would keep it
            session.add(["f2f3"], "move", "d7d5")
            self.assertTrue(finish())  # cut short
            session.comment(["e2e4"], "Better")
            self.assertFalse(finish())  # the card is at the move now: nothing more is added at the old position
        self.assertEqual(done, [("move", ["f2f3"])])
        self.assertIn({"type": "skipped", "path": ["f2f3"]}, sent)
        for text in ("Too slow", "Better"):
            self.assertIn(text, str(session.game))
        self.assertNotIn("error", [m["type"] for m in sent])

    def test_a_move_goes_before_what_waits_to_be_added_by_itself(self):
        with self.adding() as (finish, done, _):
            self.session.add([], "explain", "f2f3")
            self.session.add(["f2f3"], "auto", "")
            self.session.add([], "move", "f2f3")
            while finish():
                pass
        self.assertEqual(done, [("explain", []), ("move", []), ("auto", ["f2f3"])])

    def test_a_failed_add_says_which_and_the_next_goes_on(self):
        with self.adding(fails=("explain",)) as (finish, done, sent), self.assertLogs(self.module.log, "ERROR"):
            self.session.add([], "explain", "f2f3")
            with self.assertRaises(KeyError):
                self.session.comment(["a2a3"], "Not in the game")
            self.session.add([], "move", "d2d4")
            while finish():
                pass
        self.assertEqual([m["action"] for m in sent if m["type"] == "error"], ["explain"])
        self.assertEqual(done, [("move", [])])

    def test_a_refused_comment_does_not_break_the_add_in_progress(self):
        with self.adding() as (finish, done, sent):
            self.session.add([], "move", "d2d4")
            with self.assertRaises(KeyError):
                self.session.comment(["a2a3"], "Not in the game")
            finish()
        self.assertEqual(done, [("move", [])])
        self.assertEqual(sent[-1]["path"], ["d2d4"])

    def test_switching_the_threats_on_looks_for_them_and_off_does_not(self):
        session = self.session
        session.live = mock.Mock(with_threats=False)
        session.live.look.return_value = 4
        session.generation, session.path = 3, ["f2f3"]
        self.mw.pm.profile = {}
        with mock.patch.object(self.expand, "_session", session):
            for shown, looks in (("sf maia threats", 1), ("sf threats", 1), ("sf", 1), ("sf threats", 2)):
                self.ask(session.opts, op="arrows", shown=shown)
                self.assertEqual(session.live.with_threats, "threats" in shown)
                self.assertEqual(session.live.look.call_count, looks, shown)

    def test_engines_set_up_later_are_used_on_the_same_card(self):
        opts = self.session.opts
        ready = type(opts)(pgn_dir=opts.pgn_dir, stockfish_path="sf", maia_model="maia")
        self.session.open = mock.Mock()
        with mock.patch.object(self.expand, "_session", self.session):
            self.ask(ready, op="open", path=[])
        self.session.open.assert_called_once()
        self.assertIs(self.session.opts, opts)  # what the session's engines have too
        self.assertEqual((opts.stockfish_path, opts.maia_model), ("sf", "maia"))

    def hold(self, ply, on_screen, depth=22):
        """The live search finds that the move at `ply` holds, while the card of the mistake at `on_screen` is shown."""
        card = next(c for c in self.note.cards() if c.ord + 1 == on_screen)
        card.load = mock.Mock()
        self.mw.reviewer.card = card
        self.session.held.note(ply, depth, 1, False)
        self.session._tell()

    def leave(self, save=False):
        """The player answers the card. Returns whether the answer goes on."""
        with (
            mock.patch.object(self.expand, "_session", self.session),
            mock.patch.object(self.expand, "askUser", return_value=save),
        ):
            return self.expand._on_answer((True, 3), self.mw.reviewer, self.mw.reviewer.card)[0]

    def cards(self):
        return [c.ord + 1 for n in self.col.find_notes("") for c in self.col.get_note(n).cards()]

    def test_the_card_on_screen_goes_when_it_is_left(self):
        self.hold(3, on_screen=3)
        self.module.tooltip.assert_called_once()
        self.mw.reviewer.nextCard.assert_not_called()  # a comment may be being written
        self.assertEqual((self.cards(), self.file.read_text()), ([1, 3], GAME))
        self.assertFalse(self.leave())
        self.mw.reviewer.nextCard.assert_called_once()
        self.assertIsNone(self.mw.reviewer.card)  # not kept as the previous card
        self.assertEqual(self.cards(), [1])
        self.assertIn("2. g4 $1", self.file.read_text())
        self.assertIn("( 2. Nc3 $1 )", self.file.read_text())

    def test_a_card_stays_when_a_deeper_search_takes_it_back_or_was_not_deep_enough(self):
        self.hold(3, on_screen=3, depth=13)
        self.hold(1, on_screen=3)
        self.session.held.note(1, 23, None, False)
        self.assertTrue(self.leave())
        self.assertEqual((self.cards(), self.file.read_text()), ([1, 3], GAME))

    def test_another_card_of_the_game_goes_and_the_answer_counts(self):
        self.hold(1, on_screen=3)
        self.assertTrue(self.leave())
        self.mw.reviewer.nextCard.assert_not_called()
        self.assertEqual(self.cards(), [3])

    def test_the_mark_goes_from_the_file_when_the_note_was_deleted(self):
        self.hold(3, on_screen=3)
        self.col.remove_notes([self.note.id])
        self.mw.reviewer.card = None
        self.session.clear()
        self.assertIn("2. g4 $1", self.file.read_text())  # or the next sync would make the card again

    def test_closing_the_reviewer_removes_the_card_without_another(self):
        self.hold(3, on_screen=3)
        with (
            mock.patch.object(self.expand, "_session", self.session),
            mock.patch.object(self.expand, "shared"),
        ):
            self.expand._quit()
        self.mw.reviewer.nextCard.assert_not_called()
        self.assertEqual(self.cards(), [1])

    def test_what_was_added_on_the_card_is_saved_only_when_wanted(self):
        for save in (False, True):
            self.setUp()
            f3 = self.session.game.variations[0]
            f3.add_variation(f3.board().parse_san("d5"))
            self.session.comment(["f2f3"], "Mine, today.")
            self.hold(1, on_screen=1)
            self.assertFalse(self.leave(save))
            text = self.file.read_text()
            self.assertIn("1. f3 $1", text)
            self.assertEqual(("d5" in text, "Mine, today." in text), (save, save))

    def test_a_mark_the_saved_game_does_not_have_takes_no_card(self):
        self.file.write_text(GAME.replace("2. g4 $4", "2. g4"))  # changed under the session
        self.hold(3, on_screen=3)
        self.assertTrue(self.leave())
        self.assertEqual(self.cards(), [1, 3])

    def test_an_opponents_move_changes_the_game_without_an_undo_step(self):
        self.file.write_text(GAME.replace("Qh4#", "Qh4# $2"))
        undo = self.col.undo_status().undo
        self.hold(4, on_screen=1)
        self.assertTrue(self.leave())
        self.assertNotIn("Qh4# $2", self.file.read_text())
        self.assertEqual(self.cards(), [1, 3])
        self.assertEqual(self.col.undo_status().undo, undo)

    def test_the_last_card_takes_the_note_and_undoing_that_does_not_last(self):
        from knightly_review import collection

        self.hold(1, on_screen=1)
        self.hold(3, on_screen=3)
        self.assertFalse(self.leave())
        self.assertEqual(self.col.find_notes(""), [])
        self.col.undo()
        self.assertEqual(self.cards(), [1, 3])
        collection.sync(self.col, self.file.parent, ["me"], "Games", self.file.parent.parent / "card")
        self.assertEqual(self.col.find_notes(""), [])


if __name__ == "__main__":
    unittest.main()
