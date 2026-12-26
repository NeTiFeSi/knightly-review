"""The live analysis and the game database behind the back of a card, with stand-ins for the engines and Anki."""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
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
            live = self.expand.Live(self.opts, {}, True, mock.Mock(), mock.Mock(), mock.Mock(), mock.Mock())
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

    def test_the_live_analysis_starts_again_after_a_failure_when_asked(self):
        tried, sent = threading.Semaphore(0), []
        fails = [True, True, False]

        def analyse(*_):
            tried.release()
            if fails.pop(0):
                raise RuntimeError("engine process died")

        mw = mock.Mock()
        mw.taskman.run_on_main = lambda f: f()
        with (
            mock.patch.object(self.expand, "mw", mw),
            mock.patch.object(self.expand, "_send", sent.append),
            self.assertLogs(self.expand.log, "ERROR"),
        ):
            live = self.live(analyse)
            for errors in (1, 2, 2):
                live.look("board", [])
                self.assertTrue(tried.acquire(timeout=5))
                self.assertFalse(tried.acquire(timeout=0.1))  # not by itself
                self.assertEqual(len(sent), errors)
        self.assertIn("engine process died", sent[0]["error"])

    def test_maias_moves_are_judged_among_themselves_on_the_players_turn(self):
        from knightly_review.vendor import chess

        uci = chess.Move.from_uci
        scores = {uci("e2e4"): 30, uci("d2d4"): 25, uci("f2f3"): -300}
        asked = []

        def analysis(board, _limit, multipv, root_moves):
            asked.append(root_moves and [m.uci() for m in root_moves])
            moves = [m for m in scores if m in (root_moves or board.legal_moves)][:multipv]
            infos = [{"pv": [m], "score": chess.engine.PovScore(chess.engine.Cp(scores[m]), True)} for m in moves]
            running = mock.MagicMock(multipv=infos)
            running.__enter__.return_value = running
            return running

        policy = [(uci("f2f3"), 0.6), (uci("d2d4"), 0.3), (uci("e2e4"), 0.1)]
        for mine, searched in ((True, [None, ["f2f3", "d2d4", "e2e4"]]), (False, [None])):
            live = self.live(lambda *_: None)
            live.mine, live._generation = mine, 1
            asked.clear()
            for _ in range(2):  # the second time it is known
                live._judge_replies(mock.Mock(analysis=analysis), 1, chess.Board(), policy)
            self.assertEqual(asked, searched)
            self.assertEqual(live.replies.call_count, 2)
            found = {m["uci"]: m["nag"] for m in live.replies.call_args.args[1]}
            self.assertEqual(found, {"d2d4": 1, "f2f3": 4})
        live = self.live(lambda *_: None)
        live.mine, live._generation = True, 1
        live._judge_replies(mock.Mock(analysis=analysis), 1, chess.Board(), [(uci("e2e4"), 0.99)])
        self.assertEqual([m["nag"] for m in live.replies.call_args.args[1]], [1])  # marked, though it is the only one

    def test_threats_are_found_for_the_side_that_is_not_to_move(self):
        from knightly_review.vendor import chess

        board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2")  # Nxe5 is threatened
        scores = {"f3e5": 200, "d2d4": 90, "a2a3": 40}
        asked = []

        def analysis(at, _limit, multipv, root_moves):
            asked.append((at.turn, multipv, root_moves and [m.uci() for m in root_moves]))
            moves = [m.uci() for m in root_moves] if root_moves else list(scores)[:2] if at.turn else ["b8c6"]
            infos = [
                {
                    "pv": [chess.Move.from_uci(m)],
                    "score": chess.engine.PovScore(chess.engine.Cp(scores.get(m, 40)), True),
                }
                for m in moves
            ]
            running = mock.MagicMock(multipv=infos)
            running.__enter__.return_value = running
            return running

        live = self.live(lambda *_: None)
        live._generation = 1
        live.ratings = {chess.WHITE: 1500, chess.BLACK: 1500}
        maia = mock.Mock(policy=lambda *_: [(chess.Move.from_uci("a2a3"), 0.7), (chess.Move.from_uci("f3e5"), 0.2)])
        for _ in range(2):  # the second time they are known
            live._find_threats(mock.Mock(analysis=analysis), maia, 1, board)
        self.assertEqual(asked, [(False, 1, None), (True, 5, None), (True, 1, ["a2a3"])])
        (threat,) = live.threats.call_args.args[1]
        self.assertEqual((threat["uci"], threat["expected"]), ("f3e5", True))
        self.assertEqual(live.threats.call_count, 2)

    def test_the_card_is_told_whose_arrows_were_shown_last(self):
        mw = mock.Mock(**{"reviewer.state": "question", "pm.profile": {}})
        with mock.patch.object(self.expand, "mw", mw), mock.patch.object(self.expand, "_ours", return_value=True):
            self.assertNotIn("KnightlyArrows", self.expand._on_card_html("", None, "reviewAnswer"))
            for shown in ("maia", ""):
                self.expand._handle({"op": "arrows", "shown": shown})
                html = self.expand._on_card_html("", None, "reviewAnswer")
                self.assertIn(f'window.KnightlyArrows = "{shown}";', html)

    def test_the_card_is_told_the_effects_chosen_last(self):
        mw = mock.Mock(**{"reviewer.state": "question", "pm.profile": {}})
        with mock.patch.object(self.expand, "mw", mw), mock.patch.object(self.expand, "_ours", return_value=True):
            self.assertNotIn("KnightlyEffects", self.expand._on_card_html("", None, "reviewQuestion"))
            self.expand._handle({"op": "effects", "chosen": "sound=0 volume=50</script>"})
            html = self.expand._on_card_html("", None, "reviewQuestion")
            self.assertIn('window.KnightlyEffects = "sound=0 volume=50\\u003c/script>";', html)

    def test_the_space_bar_is_the_focused_controls(self):
        answer, other = mock.Mock(), mock.Mock()
        shortcuts = [(" ", answer), ("e", other)]
        self.expand._on_shortcuts("review", shortcuts)
        mw = mock.Mock()
        with mock.patch.object(self.expand, "mw", mw), mock.patch.object(self.expand, "_ours", return_value=True):
            self.expand._handle({"op": "keys", "here": True})
            shortcuts[0][1]()
            answer.assert_not_called()
            mw.reviewer.web.eval.assert_called_once()
            self.expand._forget_keys(None)  # another card, or its other side
            shortcuts[0][1]()
            answer.assert_called_once()
        self.assertIs(shortcuts[1][1], other)

    def test_the_front_is_told_who_finds_a_move(self):
        from knightly_review.vendor import chess

        def policy(board, rating, _theirs):
            found = "g1f3" if rating >= 2000 else "a2a3"
            return [(chess.Move.from_uci(found), 0.9)]

        def answer(shown, model="m", policy=policy):
            """`shown`: the card on screen when the answer comes."""
            note = {"Key": "lichess-abc", "PGN": '[WhiteElo "1500"]<br>[BlackElo "1500"]<br><br>1. e4 e5 2. Qh5 *'}
            card = mock.Mock(id=1)
            card.note.return_value = note
            mw = mock.Mock(**{"reviewer.state": "question", "reviewer.card": card})

            def run(work, done, uses_collection):
                future = concurrent.futures.Future()
                try:
                    future.set_result(work())
                except RuntimeError as e:
                    future.set_exception(e)
                mw.reviewer.card = mock.Mock(id=shown)
                done(future)

            mw.taskman.run_in_background = run
            maia = mock.Mock(policy=policy)
            with (
                mock.patch.object(self.expand, "mw", mw),
                mock.patch.object(self.expand, "_ours", return_value=True),
                mock.patch.object(self.expand, "_send") as send,
                mock.patch.object(self.expand.walk, "open_maia", lambda _: maia),
                mock.patch.object(self.expand.settings, "options", return_value=mock.Mock(maia_model=model)),
            ):
                self.expand._handle({"op": "from", "path": ["e2e4", "e7e5"], "move": "g1f3"})
            self.assertEqual(maia.close.call_count, bool(model))
            return [c.args[0] for c in send.call_args_list]

        self.assertEqual(answer(1), [{"type": "from", "move": "g1f3", "from": 2000}])
        self.assertEqual(answer(2), [])
        nothing = [{"type": "from", "move": "g1f3", "from": -1}]
        self.assertEqual(answer(1, model=""), nothing)
        with self.assertLogs(self.expand.log, "ERROR"):
            self.assertEqual(answer(1, policy=mock.Mock(side_effect=RuntimeError("boom"))), nothing)

    def test_maia_is_opened_again_after_a_failure_or_with_another_model(self):
        self.opts.maia_model = "a"
        with mock.patch.object(self.expand.walk, "open_maia", side_effect=lambda _: object()):
            maia = self.expand._Maia(self.opts)
            first = maia.get()
            self.assertIs(maia.get(), first)
            self.opts.maia_model = "b"
            second = maia.get()
            self.assertIsNot(second, first)
            maia.drop()
            self.assertIsNot(maia.get(), second)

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

    def test_a_played_game_is_told_when_its_request_fails(self):
        def answer(op, **opts):
            request = "knightly:" + json.dumps({"op": op, "id": 7, "path": [], "moves": []})
            mw = mock.Mock(**{"reviewer.state": "answer"})
            with (
                mock.patch.object(self.expand, "mw", mw),
                mock.patch.object(self.expand, "_ours", return_value=True),
                mock.patch.object(self.expand, "_send") as send,
                mock.patch.object(self.expand.settings, "options", **opts),
            ):
                self.expand._on_message((False, None), request, mock.Mock(spec=self.expand.Reviewer))
            return send.call_args.args[0]

        not_set_up = {"return_value": mock.Mock(stockfish_path="")}
        found = answer("assess", **not_set_up)
        self.assertEqual((found["type"], found["id"]), ("assessed", 7))
        self.assertIn("Set up Stockfish", found["error"])
        self.assertEqual(answer("open", **not_set_up)["type"], "error")
        with self.assertLogs(self.expand.log, "ERROR"):
            found = answer("assess", side_effect=RuntimeError("boom"))
        self.assertEqual(found, {"type": "assessed", "id": 7, "error": "boom"})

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
        session.nid, session.key, session.file, session.busy = nid, "lichess-abc", self.file, False
        session.game = expand._read(GAME)

        session.dirty, session.told = False, False
        session.adding, session.waiting, session.written, session.source = "", [], [], "lichess"
        session.held = expand.explore.Held(session.game, 12)
        for name in ("grower", "live", "judge"):
            setattr(session, name, mock.Mock())

    def ask(self, opts, **request):
        self.mw.reviewer.state = "answer"
        self.mw.reviewer.card = self.note.cards()[0]
        with (
            mock.patch.object(self.expand, "_ours", return_value=True),
            mock.patch.object(self.expand.settings, "options", return_value=opts),
            mock.patch.object(self.expand, "_send") as send,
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
                raise self.expand.http.Cancelled()
            if action in fails:
                raise RuntimeError("engine process died")
            done.append((action, path))
            return [*path, move]

        def finish():
            work, then = jobs.pop(0)
            future = concurrent.futures.Future()
            try:
                future.set_result(work())
            except (self.expand.http.Cancelled, RuntimeError) as e:
                future.set_exception(e)
            then(future)
            return bool(jobs)

        with (
            mock.patch.object(self.expand, "_session", self.session),
            mock.patch.object(self.expand.explore, "expand", expand),
            mock.patch.object(self.expand, "_send", sent.append),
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
        with self.adding(fails=("explain",)) as (finish, done, sent), self.assertLogs(self.expand.log, "ERROR"):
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
        self.expand.tooltip.assert_called_once()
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
