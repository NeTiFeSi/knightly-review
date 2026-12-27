"""What a card asks for during a review, with stand-ins for the engines and Anki."""

import concurrent.futures
import json
from unittest.mock import Mock

import pytest
from aqt.qt import QApplication, QKeyEvent, QMessageBox, Qt, QTimer
from knightly_review import expand
from knightly_review.vendor import chess


@pytest.fixture
def mw(mocker):
    """Anki's window, with one of our cards in the reviewer."""
    mocker.patch.object(expand, "_ours", return_value=True)
    return mocker.patch.object(expand, "mw", Mock(**{"reviewer.state": "question", "pm.profile": {}}))


@pytest.mark.usefixtures("mw")
def test_the_card_is_told_whose_arrows_were_shown_last():
    assert "KnightlyArrows" not in expand._on_card_html("", None, "reviewAnswer")
    for shown in ("maia", ""):
        expand._handle({"op": "arrows", "shown": shown})
        html = expand._on_card_html("", None, "reviewAnswer")
        assert f'window.KnightlyArrows = "{shown}";' in html


@pytest.mark.usefixtures("mw")
def test_the_card_is_told_the_effects_chosen_last():
    assert "KnightlyEffects" not in expand._on_card_html("", None, "reviewQuestion")
    expand._handle({"op": "effects", "chosen": "sound=0 volume=50</script>"})
    html = expand._on_card_html("", None, "reviewQuestion")
    assert 'window.KnightlyEffects = "sound=0 volume=50\\u003c/script>";' in html


def test_the_space_bar_is_the_focused_controls(mw):
    answer, other = Mock(), Mock()
    shortcuts = [(" ", answer), ("e", other)]
    expand._on_shortcuts("review", shortcuts)
    expand._handle({"op": "keys", "here": True})
    shortcuts[0][1]()
    answer.assert_not_called()
    mw.reviewer.web.eval.assert_called_once()
    expand._forget_keys(None)  # another card, or its other side
    shortcuts[0][1]()
    answer.assert_called_once()
    assert shortcuts[1][1] is other


def test_the_front_is_told_who_finds_a_move(mw, mocker, caplog):
    def policy(board, rating, _theirs):
        found = "g1f3" if rating >= 2000 else "a2a3"
        return [(chess.Move.from_uci(found), 0.9)]

    def answer(shown, model="m", policy=policy):
        """`shown`: the card on screen when the answer comes."""
        note = {"Key": "lichess-abc", "PGN": '[WhiteElo "1500"]<br>[BlackElo "1500"]<br><br>1. e4 e5 2. Qh5 *'}
        mw.reviewer.card = Mock(id=1, **{"note.return_value": note})

        def run(work, done, uses_collection):
            future = concurrent.futures.Future()
            try:
                future.set_result(work())
            except RuntimeError as e:
                future.set_exception(e)
            mw.reviewer.card = Mock(id=shown)
            done(future)

        mw.taskman.run_in_background = run
        maia = Mock(policy=policy)
        send = mocker.patch.object(expand, "send")
        mocker.patch.object(expand.walk, "open_maia", return_value=maia)
        mocker.patch.object(expand.settings, "options", return_value=Mock(maia_model=model))
        expand._handle({"op": "from", "path": ["e2e4", "e7e5"], "move": "g1f3"})
        assert maia.close.call_count == bool(model)
        return [c.args[0] for c in send.call_args_list]

    nothing = [{"type": "from", "move": "g1f3", "from": -1}]
    assert answer(1) == [{"type": "from", "move": "g1f3", "from": 2000}]
    assert answer(2) == []
    assert answer(1, model="") == nothing
    assert not caplog.records
    assert answer(1, policy=Mock(side_effect=RuntimeError("boom"))) == nothing
    assert [(r.name, r.levelname) for r in caplog.records] == [(expand.log.name, "ERROR")]


def test_a_played_game_is_told_when_its_request_fails(mw, mocker, caplog):
    mw.reviewer.state = "answer"

    def answer(op, **opts):
        send = mocker.patch.object(expand, "send")
        mocker.patch.object(expand.settings, "options", **opts)
        request = "knightly:" + json.dumps({"op": op, "id": 7, "path": [], "moves": []})
        expand._on_message((False, None), request, Mock(spec=expand.Reviewer))
        return send.call_args.args[0]

    not_set_up = {"return_value": Mock(stockfish_path="")}
    found = answer("assess", **not_set_up)
    assert (found["type"], found["id"]) == ("assessed", 7)
    assert "Set up Stockfish" in found["error"]
    assert answer("open", **not_set_up)["type"] == "error"
    assert not caplog.records
    assert answer("assess", side_effect=RuntimeError("boom")) == {"type": "assessed", "id": 7, "error": "boom"}
    assert [(r.name, r.levelname) for r in caplog.records] == [(expand.log.name, "ERROR")]


@pytest.mark.parametrize(("button", "chosen"), [("Yes", "always"), ("No", "never")])
def test_whether_to_save_is_asked_until_the_choice_is_remembered(mocker, button, chosen):
    _app = QApplication.instance() or QApplication([])
    mocker.patch.object(expand, "mw", None)
    config = {"deck": "Mine", "save_changes": "ask"}
    mocker.patch.object(expand.settings, "load", side_effect=lambda: dict(config))
    mocker.patch.object(expand.settings, "save", side_effect=config.update)
    remember, asked = False, []

    def answer(box):
        asked.append(box.text())
        box.checkBox().setChecked(remember)
        return QMessageBox.StandardButton[button]

    mocker.patch.object(QMessageBox, "exec", answer)
    save = button == "Yes"
    assert expand._wants_saving() == save
    assert config["save_changes"] == "ask"
    remember = True
    assert expand._wants_saving() == save
    assert config == {"deck": "Mine", "save_changes": chosen}
    assert expand._wants_saving() == save
    assert len(asked) == 2


@pytest.mark.parametrize("dismiss", ["escape", "close"])
def test_dismissing_the_question_remembers_nothing(mocker, dismiss):
    _app = QApplication.instance() or QApplication([])
    mocker.patch.object(expand, "mw", None)
    mocker.patch.object(expand.settings, "load", return_value={})
    save = mocker.patch.object(expand.settings, "save")

    def act():
        box = QApplication.activeModalWidget()
        shown = [b.text() for b in box.buttons() if b.isVisible()]
        assert len(shown) == 2, shown
        box.checkBox().setChecked(True)
        if dismiss == "escape":
            for kind in (QKeyEvent.Type.KeyPress, QKeyEvent.Type.KeyRelease):
                QApplication.sendEvent(box, QKeyEvent(kind, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        else:
            box.close()

    QTimer.singleShot(50, act)
    assert not expand._wants_saving()
    save.assert_not_called()


def test_the_answer_counts_when_it_cannot_be_remembered(mocker, caplog):
    _app = QApplication.instance() or QApplication([])
    mocker.patch.object(expand, "mw", None)
    mocker.patch.object(expand.settings, "load", return_value={})
    mocker.patch.object(expand.settings, "save", side_effect=OSError("read-only"))

    def answer(box):
        box.checkBox().setChecked(True)
        return QMessageBox.StandardButton.Yes

    mocker.patch.object(QMessageBox, "exec", answer)
    assert expand._wants_saving()
    assert [r.levelname for r in caplog.records] == ["ERROR"]
