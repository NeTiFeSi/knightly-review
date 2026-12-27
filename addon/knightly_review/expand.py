"""What a card asks for during a review, and the hooks that tie it to Anki's reviewer.

While the back is shown, a `Session` holds the card's game and has Stockfish and Maia-3 at work on it.
"""

from __future__ import annotations

import html
import json
import logging
from collections.abc import Callable
from typing import Any

from aqt import gui_hooks, mw
from aqt.qt import QCheckBox, QMessageBox
from aqt.reviewer import Reviewer
from aqt.utils import tooltip

from . import collection as kc
from . import settings
from .engine import shared
from .session import Session, parse, send
from .vendor.knightly import explore, reach, walk

log = logging.getLogger(__name__)

PREFIX = "knightly:"
ARROWS = "knightlyArrows"  # in Anki's profile: whose arrows the back shows
EFFECTS = "knightlyEffects"  # the same for the volume of the sounds, and whether messages are shown


def _ours(card: Any) -> bool:
    return card is not None and card.note_type()["name"] == kc.MODEL


_session: Session | None = None


def _quit() -> None:
    """The reviewer is closing, or the profile."""
    _leave()
    shared.close()


def _leave() -> bool:
    """The back is going away: stop the engines, save what was done on it if the player wants that, and remove the cards
    of mistakes that turned out to hold. Returns whether the reviewer's card is one of those."""
    global _session
    session = _session
    if session is None or session.closed:  # closed: the question below is open
        return False
    session.close()
    try:
        if session.dirty and mw.col is not None and _wants_saving():
            _save_leaving(session)
        return mw.col is not None and session.clear()
    finally:
        # Not before: what the card still sends while the question is open belongs to this session.
        if _session is session:
            _session = None


def _save_leaving(session: Session) -> None:
    """An error is told and goes no further: Anki drops a hook that raises, for all cards to come."""
    try:
        session.save()
    except Exception as e:
        log.exception("%s: what was added could not be saved:\n%s", session.key, session.game)
        tooltip(f"Could not save what you added to this game: {html.escape(str(e))}", period=8000)


def _wants_saving() -> bool:
    """Whether to save what the player added to a game: what they chose for good, or else what they answer now."""
    chosen = settings.load().get("save_changes")
    if chosen in ("always", "never"):
        return chosen == "always"
    yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
    box = QMessageBox(mw)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("Knightly Review")
    box.setText("Save the moves and comments you added to this game?")
    box.setStandardButtons(yes | no)
    box.setDefaultButton(yes)
    dismissed = box.addButton(QMessageBox.StandardButton.Cancel)  # Escape or closing it: No, but only this time
    assert dismissed is not None
    dismissed.hide()
    box.setEscapeButton(dismissed)
    remember = QCheckBox("Remember my choice and don't ask again")
    remember.setToolTip("You can change it in Tools → Knightly Review → Settings.")
    box.setCheckBox(remember)
    answer = box.exec()
    if remember.isChecked() and answer in (yes, no):
        try:
            settings.save({**settings.load(), "save_changes": "always" if answer == yes else "never"})
        except Exception:  # asked again the next time; the answer still counts
            log.exception("the choice could not be remembered")
    return answer == yes


_grade: tuple[int, int] | None = None  # (card id, the ease the front's tries earned)


def _default_ease(reviewer: Any, original: Callable[[Any], int]) -> int:
    """The answer button Anki preselects: what the tries on the front earned, Again without any."""
    card = reviewer.card
    if not _ours(card):
        return original(reviewer)
    ease = _grade[1] if _grade is not None and _grade[0] == card.id else 1
    return min(ease, mw.col.sched.answerButtons(card))


def _forget_grade(_card: Any) -> None:
    global _grade
    _grade = None


_keys_there = False  # whether a control of the card that wants the space bar has the focus


def _forget_keys(_card: Any) -> None:
    global _keys_there
    _keys_there = False


def _on_shortcuts(state: str, shortcuts: list[tuple[Any, Callable]]) -> None:
    """The space bar works a control of the card that has the focus, instead of answering the card."""

    def shared(original: Callable) -> Callable:
        def pressed() -> None:
            if _keys_there and _ours(mw.reviewer.card):
                mw.reviewer.web.eval("document.activeElement.click()")
            else:
                original()

        return pressed

    if state == "review":
        shortcuts[:] = [(key, shared(do) if key == " " else do) for key, do in shortcuts]


def _shows_threats() -> bool:
    return "threats" in str((mw.pm.profile or {}).get(ARROWS, "")).split()


def _refuse(request: dict[str, Any], error: str) -> None:
    """Tell the card why. A game being played waits for the answer to its own request, and shows no other errors."""
    if request.get("op") == "assess":
        send({"type": "assessed", "id": request["id"], "error": error})
    else:
        send({"type": "error", "error": error, "action": request.get("action")})


def _find_from(card: Any, path: list[str], move: str) -> None:
    """Tell the front from which rating Maia-3 expects `move`, for a game annotated before that was kept. The front
    waits for an answer, so it gets one without Maia-3 too."""
    opts = settings.options()
    if not opts.maia_model:
        return send({"type": "from", "move": move, "from": reach.NOTHING})
    note = card.note()
    source, text = note["Key"].split("-", 1)[0], kc.pgn_text(note["PGN"])

    def work() -> int:
        maia = walk.open_maia(opts)
        try:
            return explore.found_from(parse(text), source, path, move, maia)
        finally:
            maia.close()

    def done(future: Any) -> None:
        try:
            rating = future.result()
        except Exception:
            log.exception("Maia-3 could not say who finds %s", move)
            rating = reach.NOTHING
        if mw.reviewer.card is not None and mw.reviewer.card.id == card.id:
            send({"type": "from", "move": move, "from": rating})

    mw.taskman.run_in_background(work, done, uses_collection=False)


Request = dict[str, Any]


def _keep_grade(card: Any, request: Request) -> None:
    global _grade
    if request.get("ease") in (1, 2, 3, 4):
        _grade = (card.id, request["ease"])


def _remember(key: str, value: object) -> None:
    assert mw.pm.profile is not None  # one is open during a review
    mw.pm.profile[key] = str(value)


def _keep_arrows(card: Any, request: Request) -> None:
    _remember(ARROWS, request.get("shown", ""))
    if _session is not None and _session.nid == card.nid:
        _session.show_threats(_shows_threats())


def _keep_effects(_card: Any, request: Request) -> None:
    _remember(EFFECTS, request.get("chosen", ""))


def _keep_keys(_card: Any, request: Request) -> None:
    global _keys_there
    _keys_there = bool(request.get("here"))


def _save(session: Session, _path: list[str], _request: Request) -> None:
    session.save()
    send({"type": "game", "pgn": str(session.game), "dirty": False})


# What either side of the card asks for, by its `op`.
ON_CARD: dict[str, Callable[[Any, Request], None]] = {
    "grade": _keep_grade,
    "arrows": _keep_arrows,
    "effects": _keep_effects,
    "keys": _keep_keys,
    "from": lambda card, r: _find_from(card, r["path"], r["move"]),
}
# What the back asks for of its game.
ON_GAME: dict[str, Callable[[Session, list[str], Request], None]] = {
    "open": lambda session, path, r: session.open(path),
    "add": lambda session, path, r: session.add(path, r["action"], r.get("move", "")),
    "comment": lambda session, path, r: session.comment(path, r["text"], r.get("typing", False)),
    "pause": lambda session, path, r: session.pause(),
    "assess": lambda session, path, r: session.assess(r["id"], path, r["moves"]),
    "save": _save,
}
NEED_NO_ENGINE = ("comment", "save")


def _handle(request: Request) -> None:
    card, op = mw.reviewer.card, request["op"]
    if not _ours(card):
        return
    if op in ON_CARD:
        ON_CARD[op](card, request)
    elif mw.reviewer.state == "answer":
        opts = settings.options()
        if op not in NEED_NO_ENGINE and not (opts.stockfish_path and opts.maia_model):
            return _refuse(request, "Set up Stockfish and Maia-3 in Tools → Knightly Review → Settings.")
        session = _session_of(card, opts)
        if session.closed and op not in NEED_NO_ENGINE:  # the player is leaving the card
            return
        ON_GAME[op](session, request.get("path", []), request)


def _session_of(card: Any, opts: Any) -> Session:
    global _session
    if _session is None or _session.nid != card.nid:
        _leave()
        mine = card.ord % 2 == 0  # the cloze number is the mistake's ply
        _session = Session(card.note(), opts, mine, _shows_threats())
    elif opts.stockfish_path and opts.maia_model:
        # They may have been set up, or corrected, since the card was opened; its engines share these options.
        _session.opts.stockfish_path, _session.opts.maia_model = opts.stockfish_path, opts.maia_model
    return _session


def _on_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith(PREFIX) or not isinstance(context, Reviewer):
        return handled
    request = json.loads(message[len(PREFIX) :])
    try:
        _handle(request)
    except Exception as e:
        log.exception("a request from the card failed")
        _refuse(request, str(e) or type(e).__name__)
    return (True, None)


def _on_card_html(text: str, card: Any, kind: str) -> str:
    if kind.startswith("review") and _ours(card):
        kept = ""
        for key, name in ((ARROWS, "KnightlyArrows"), (EFFECTS, "KnightlyEffects")):
            value = (mw.pm.profile or {}).get(key)
            if value is not None:
                kept += f" window.{name} = {json.dumps(value)};".replace("<", "\\u003c")
        return f"<script>window.KnightlyDesktop = true;{kept}</script>" + text
    return text


def _on_answer(proceed: tuple[bool, Any], reviewer: Any, card: Any) -> tuple[bool, Any]:
    if not _leave():
        return proceed
    _next()  # the card is gone: there is nothing to answer
    return (False, proceed[1])


def _on_question(_card: Any) -> None:
    if _leave():
        _next()


def _next() -> None:
    mw.reviewer.card = None  # not the previous card either
    mw.reviewer.nextCard()


def setup() -> None:
    gui_hooks.webview_did_receive_js_message.append(_on_message)
    gui_hooks.card_will_show.append(_on_card_html)
    gui_hooks.reviewer_will_answer_card.append(_on_answer)
    gui_hooks.reviewer_did_show_question.append(_on_question)
    gui_hooks.reviewer_will_end.append(_quit)
    gui_hooks.reviewer_did_show_question.append(_forget_grade)
    gui_hooks.reviewer_did_show_question.append(_forget_keys)
    gui_hooks.reviewer_did_show_answer.append(_forget_keys)
    gui_hooks.state_shortcuts_will_change.append(_on_shortcuts)
    original = Reviewer._defaultEase
    Reviewer._defaultEase = lambda self: _default_ease(self, original)  # type: ignore[method-assign,assignment,return-value]
    gui_hooks.profile_will_close.append(_quit)
