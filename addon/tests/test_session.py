"""The game behind the back of a card, on a real collection, with stand-ins for the engines."""

import concurrent.futures
import threading
from unittest.mock import Mock

import pytest
from knightly_review import collection, expand, session
from knightly_review.vendor.knightly.options import Account, Options
from sample import GAME


class Review:
    """A card of the game in the reviewer, on a real collection, and the session behind it."""

    def __init__(self, col, file, card_dir, mocker):
        self.col, self.file, self.mocker = col, file, mocker
        collection.sync(col, file.parent, ["me"], "Games", card_dir)
        (nid,) = col.find_notes("")
        self.note = col.get_note(nid)
        self.mw = Mock(col=col)
        mocker.patch.object(expand, "mw", self.mw)
        mocker.patch.object(session, "mw", self.mw)
        self.tooltip = mocker.patch.object(session, "tooltip")
        self.session = made = object.__new__(session.Session)
        made.opts = Options(accounts=[Account("lichess", "me")], pgn_dir=str(file.parent))
        made.nid, made.key, made.file, made.busy, made.closed = nid, "lichess-abc", file, False, False
        made.game = session.parse(GAME)
        made.dirty, made.told = False, False
        made.adding, made.waiting, made.written, made.source = "", [], [], "lichess"
        made.held = session.explore.Held(made.game, 12)
        made.grower, made.live, made.judge = Mock(), Mock(), Mock()

    def open(self):
        """The session is the one of the card on screen."""
        self.mocker.patch.object(expand, "_session", self.session)

    def ask(self, opts, **request):
        self.mw.reviewer.state = "answer"
        self.mw.reviewer.card = self.note.cards()[0]
        self.mocker.patch.object(expand, "_ours", return_value=True)
        self.mocker.patch.object(expand.settings, "options", return_value=opts)
        send = self.mocker.patch.object(expand, "send")
        self.mocker.patch.object(session, "send", send)
        expand._handle(request)
        return send.call_args.args[0] if send.called else None

    def hold(self, ply, on_screen, depth=22):
        """The live search finds that the move at `ply` holds, while the card of the mistake at `on_screen` is shown."""
        card = next(c for c in self.note.cards() if c.ord + 1 == on_screen)
        card.load = Mock()
        self.mw.reviewer.card = card
        self.session.held.note(ply, depth, 1, False)
        self.session._tell()

    def leave(self, save=False):
        """The player answers the card. Returns whether the answer goes on."""
        self.open()
        self.mocker.patch.object(expand, "_wants_saving", side_effect=save if callable(save) else lambda: save)
        return expand._on_answer((True, 3), self.mw.reviewer, self.mw.reviewer.card)[0]

    def cards(self):
        return [c.ord + 1 for n in self.col.find_notes("") for c in self.col.get_note(n).cards()]


class Adding:
    """Adds run when told to: what was done and what was sent."""

    def __init__(self, review, mocker):
        self.jobs, self.done, self.sent, self.fails = [], [], [], ()
        review.mw.taskman.run_in_background = lambda work, then, **_: self.jobs.append((work, then))
        grower = review.session.grower
        grower.cancel = threading.Event()
        grower.stop.side_effect = grower.cancel.set
        review.session.path = ["f2f3"]
        review.open()
        mocker.patch.object(session.explore, "expand", self.expand)
        mocker.patch.object(session, "send", self.sent.append)

    def expand(self, _game, _source, path, action, move, _opts, _grower, cancel):
        if cancel.is_set():
            raise session.http.Cancelled()
        if action in self.fails:
            raise RuntimeError("engine process died")
        self.done.append((action, path))
        return [*path, move]

    def finish(self):
        """Ends the add in progress. Returns whether another waits."""
        work, then = self.jobs.pop(0)
        future = concurrent.futures.Future()
        try:
            future.set_result(work())
        except (session.http.Cancelled, RuntimeError) as e:
            future.set_exception(e)
        then(future)
        return bool(self.jobs)


@pytest.fixture
def review(col, file, card_dir, mocker):
    return Review(col, file, card_dir, mocker)


@pytest.fixture
def adding(review, mocker):
    return Adding(review, mocker)


def test_a_comment_needs_no_engine(review, mocker):
    nothing = Options(pgn_dir=review.session.opts.pgn_dir)
    mocker.patch.object(expand, "_session", None)
    assert review.ask(nothing, op="open", path=[])["type"] == "error"
    assert expand._session is None
    assert review.ask(nothing, op="comment", path=["f2f3"], text="Too slow")["dirty"]
    made = expand._session
    try:
        review.ask(nothing, op="save")
    finally:
        made.live.close()
        made.judge.close()
    assert "Too slow" in review.file.read_text()


def test_adding_by_itself_loses_no_comment_and_gives_way_to_a_move(review, adding):
    review.session.add(["f2f3"], "auto", "")
    review.session.comment(["f2f3"], "Too slow")
    assert review.session.dirty
    assert "Too slow" in str(review.session.game)  # leaving or saving now would keep it
    review.session.add(["f2f3"], "move", "d7d5")
    assert adding.finish()  # cut short
    review.session.comment(["e2e4"], "Better")
    assert not adding.finish()  # the card is at the move now: nothing more is added at the old position
    assert adding.done == [("move", ["f2f3"])]
    assert {"type": "skipped", "path": ["f2f3"]} in adding.sent
    for text in ("Too slow", "Better"):
        assert text in str(review.session.game)
    assert "error" not in [m["type"] for m in adding.sent]


def test_a_move_goes_before_what_waits_to_be_added_by_itself(review, adding):
    review.session.add([], "explain", "f2f3")
    review.session.add(["f2f3"], "auto", "")
    review.session.add([], "move", "f2f3")
    while adding.finish():
        pass
    assert adding.done == [("explain", []), ("move", []), ("auto", ["f2f3"])]


def test_a_failed_add_says_which_and_the_next_goes_on(review, adding, caplog):
    adding.fails = ("explain",)
    review.session.add([], "explain", "f2f3")
    with pytest.raises(KeyError):
        review.session.comment(["a2a3"], "Not in the game")
    review.session.add([], "move", "d2d4")
    while adding.finish():
        pass
    assert {(r.name, r.levelname) for r in caplog.records} == {(session.log.name, "ERROR")}
    assert [m["action"] for m in adding.sent if m["type"] == "error"] == ["explain"]
    assert adding.done == [("move", [])]


def test_a_refused_comment_does_not_break_the_add_in_progress(review, adding):
    review.session.add([], "move", "d2d4")
    with pytest.raises(KeyError):
        review.session.comment(["a2a3"], "Not in the game")
    adding.finish()
    assert adding.done == [("move", [])]
    assert adding.sent[-1]["path"] == ["d2d4"]


def test_switching_the_threats_on_looks_for_them_and_off_does_not(review):
    review.session.live = Mock(with_threats=False)
    review.session.live.look.return_value = 4
    review.session.generation, review.session.path = 3, ["f2f3"]
    review.mw.pm.profile = {}
    review.open()
    for shown, looks in (("sf maia threats", 1), ("sf threats", 1), ("sf", 1), ("sf threats", 2)):
        review.ask(review.session.opts, op="arrows", shown=shown)
        assert review.session.live.with_threats == ("threats" in shown)
        assert review.session.live.look.call_count == looks, shown


def test_engines_set_up_later_are_used_on_the_same_card(review):
    opts = review.session.opts
    ready = type(opts)(pgn_dir=opts.pgn_dir, stockfish_path="sf", maia_model="maia")
    review.session.open = Mock()
    review.open()
    review.ask(ready, op="open", path=[])
    review.session.open.assert_called_once()
    assert review.session.opts is opts  # what the session's engines have too
    assert (opts.stockfish_path, opts.maia_model) == ("sf", "maia")


def test_the_card_on_screen_goes_when_it_is_left(review):
    review.hold(3, on_screen=3)
    review.tooltip.assert_called_once()
    review.mw.reviewer.nextCard.assert_not_called()  # a comment may be being written
    assert (review.cards(), review.file.read_text()) == ([1, 3], GAME)
    assert not review.leave()
    review.mw.reviewer.nextCard.assert_called_once()
    assert review.mw.reviewer.card is None  # not kept as the previous card
    assert review.cards() == [1]
    assert "2. g4 $1" in review.file.read_text()
    assert "( 2. Nc3 $1 )" in review.file.read_text()


def test_a_card_stays_when_a_deeper_search_takes_it_back_or_was_not_deep_enough(review):
    review.hold(3, on_screen=3, depth=13)
    review.hold(1, on_screen=3)
    review.session.held.note(1, 23, None, False)
    assert review.leave()
    assert (review.cards(), review.file.read_text()) == ([1, 3], GAME)


def test_another_card_of_the_game_goes_and_the_answer_counts(review):
    review.hold(1, on_screen=3)
    assert review.leave()
    review.mw.reviewer.nextCard.assert_not_called()
    assert review.cards() == [3]


def test_the_mark_goes_from_the_file_when_the_note_was_deleted(review):
    review.hold(3, on_screen=3)
    review.col.remove_notes([review.note.id])
    review.mw.reviewer.card = None
    review.session.clear()
    assert "2. g4 $1" in review.file.read_text()  # or the next sync would make the card again


def test_closing_the_reviewer_removes_the_card_without_another(review, mocker):
    review.hold(3, on_screen=3)
    review.open()
    mocker.patch.object(expand, "shared")
    expand._quit()
    review.mw.reviewer.nextCard.assert_not_called()
    assert review.cards() == [1]


@pytest.mark.parametrize("save", [False, True])
def test_what_was_added_on_the_card_is_saved_only_when_wanted(review, save):
    f3 = review.session.game.variations[0]
    f3.add_variation(f3.board().parse_san("d5"))
    review.session.comment(["f2f3"], "Mine, today.")
    review.hold(1, on_screen=1)
    assert not review.leave(save)
    text = review.file.read_text()
    assert "1. f3 $1" in text
    assert ("d5" in text, "Mine, today." in text) == (save, save)


def test_what_the_card_sends_while_the_question_is_open_is_saved_too(review):
    f3 = review.session.game.variations[0]
    f3.add_variation(f3.board().parse_san("d5"))
    review.session.dirty = True

    def answer():
        opts = Options(stockfish_path="sf", maia_model="m")
        review.ask(opts, op="comment", path=["f2f3", "d7d5"], text="Mine, today.")  # of a move not saved yet
        assert review.ask(opts, op="add", path=[], action="auto") is None  # the engines are stopped
        assert expand._leave() is False  # asks once
        return True

    assert review.leave(answer)
    assert "Mine, today." in review.file.read_text()
    assert expand._session is None


def test_an_error_while_saving_does_not_stop_the_answer(review, mocker, caplog):
    review.session.dirty = True
    mocker.patch.object(review.session, "save", side_effect=OSError("disk <full>"))
    tooltip = mocker.patch.object(expand, "tooltip")
    assert review.leave(save=True)
    assert "disk &lt;full&gt;" in tooltip.call_args.args[0]
    assert expand._session is None
    assert [r.levelname for r in caplog.records] == ["ERROR"]


def test_a_comment_still_being_typed_counts_and_is_not_answered(review):
    review.open()
    review.session.dirty = False
    assert review.ask(Options(), op="comment", path=["f2f3"], text="Mine", typing=True) is None
    assert review.session.dirty
    assert "Mine" in str(review.session.game)


def test_a_mark_the_saved_game_does_not_have_takes_no_card(review):
    review.file.write_text(GAME.replace("2. g4 $4", "2. g4"))  # changed under the session
    review.hold(3, on_screen=3)
    assert review.leave()
    assert review.cards() == [1, 3]


def test_an_opponents_move_changes_the_game_without_an_undo_step(review):
    review.file.write_text(GAME.replace("Qh4#", "Qh4# $2"))
    undo = review.col.undo_status().undo
    review.hold(4, on_screen=1)
    assert review.leave()
    assert "Qh4# $2" not in review.file.read_text()
    assert review.cards() == [1, 3]
    assert review.col.undo_status().undo == undo


def test_the_last_card_takes_the_note_and_undoing_that_does_not_last(review):
    review.hold(1, on_screen=1)
    review.hold(3, on_screen=3)
    assert not review.leave()
    assert review.col.find_notes("") == []
    review.col.undo()
    assert review.cards() == [1, 3]
    collection.sync(review.col, review.file.parent, ["me"], "Games", review.file.parent.parent / "card")
    assert review.col.find_notes("") == []
