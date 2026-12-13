"""Knightly Review for Anki desktop.

- Makes cards from your own Lichess/Chess.com games: Tools → Knightly Review
  (runner.py, ui.py; the chess work is the bundled core in vendor/knightly).
- Lets the card's settings dialog (⚙) save its settings into the note type's
  templates, so they sync to every device. The card talks to it with
  pycmd('kr:hello') and pycmd('kr:config:{json}'). It also keeps which replies a card showed
  (pycmd('kr:visits:<card key>|{json}')) in the note's Visits field, so other devices show others; they are
  written when the card is answered, as part of its undo step, or when the profile closes.
"""

from __future__ import annotations

import json
import logging
from typing import Any

try:
    from aqt import gui_hooks, mw
    from aqt.utils import tooltip
except ImportError:  # used as a library (card/tools, tests) without the Anki GUI
    gui_hooks = mw = tooltip = None

from .config_block import rewrite, validate

log = logging.getLogger(__name__)

PREFIX = "kr:"


def _card(context: Any):
    """The card shown by a reviewer or previewer, else None."""
    try:
        from aqt.reviewer import Reviewer

        if isinstance(context, Reviewer):
            return context.card
    except ImportError:
        pass
    try:
        from aqt.browser.previewer import Previewer

        if isinstance(context, Previewer):
            return context.card()
    except ImportError:
        pass
    return None


def _where(context: Any) -> str:
    """Which window shows the card: "reviewer", "previewer" or "other" (the card layout window, …)."""
    try:
        from aqt.reviewer import Reviewer

        if isinstance(context, Reviewer):
            return "reviewer"
    except ImportError:
        pass
    return "previewer" if _card(context) is not None else "other"


SEEN_NOTES = frozenset({"autograde"})  # the card's one-time notes (#94): nothing else is stored


def _seen() -> list[str]:
    """The one-time notes the card showed on this computer (its webview storage is cleared at each start)."""
    try:
        from . import settings

        return [str(x) for x in settings.load().get("seen_notes") or []]
    except Exception:
        log.exception("could not read the seen notes")
        return []


def _mark_seen(name: str) -> dict[str, Any]:
    if name not in SEEN_NOTES:
        return {"ok": False, "error": "unknown note"}
    try:
        from . import settings

        cfg = settings.load()
        seen = [str(x) for x in cfg.get("seen_notes") or []]
        if name not in seen:
            settings.save({**cfg, "seen_notes": [*seen, name]})
        return {"ok": True}
    except Exception as e:
        log.exception("could not keep a seen note")
        return {"ok": False, "error": str(e)}


def _save(card, cfg: dict[str, Any]) -> dict[str, Any]:
    err = validate(cfg)
    if err:
        return {"ok": False, "error": err}
    nt = mw.col.models.get(card.note_type()["id"])
    if not nt:
        return {"ok": False, "error": "note type not found"}
    replaced = 0
    for tmpl in nt["tmpls"]:
        for side in ("qfmt", "afmt"):
            tmpl[side], n = rewrite(tmpl[side], cfg)
            replaced += n
    if not replaced:
        return {"ok": False, "error": "no window.KR_CONFIG block in this note type's templates"}
    mw.col.models.update_dict(nt)
    out: dict[str, Any] = {"ok": True, "updated": replaced}
    # The play-out needs its engines in the media (#87): before the re-render below, whose card loads them.
    if cfg.get("playOut"):
        from . import collection as kc

        try:
            kc.ensure_engines(mw.col)
        except Exception as e:  # the settings are saved all the same: say why the play-out won't start
            log.exception("could not put the play-out engines in the media")
            out["warning"] = f"the play-out engines are not in the media ({e})"
    # Whether the update grows solution trees follows the play-out setting (#87): the stages see it now.
    try:
        from . import runner

        runner.updater.card_settings_changed()
    except Exception:
        log.exception("could not hand the card's settings to the update")
    # The reviewer renders the back from the output cached when the front was shown;
    # re-render so this card's back already uses the new settings.
    try:
        card.question(reload=True)
    except Exception:
        log.exception("could not re-render the card")
    return out


def _merge_counts(a: dict, b: dict) -> dict[str, int]:
    """The larger count of each position, so a device never lowers what another saved."""
    return {k: max(int(a.get(k, 0)), int(b.get(k, 0))) for k in set(a) | set(b)}


# Visit counts the cards reported, by card id, until they are written: {card key: counts}.
_pending_visits: dict[int, dict[str, dict[str, int]]] = {}


def _queue_visits(card: Any, payload: str) -> dict:
    """`payload` is '<card key>|<json counts>'. Kept in memory until the card is answered, or the profile closes
    (`_flush_visits`): a write now would be an undo step of its own, and Ctrl+Z would undo it instead of the last
    answer. The reviewer and the previewer alike."""
    key, _, raw = payload.partition("|")
    counts = json.loads(raw)
    if not key or not isinstance(counts, dict):
        return {"ok": False}
    counts = {str(k): int(v) for k, v in counts.items()}
    by_key = _pending_visits.setdefault(card.id, {})
    by_key[key] = _merge_counts(by_key.get(key, {}), counts)
    return {"ok": True}


def _write_judged(card: Any, payload: str) -> dict:
    """`payload` is JSON {"key": card key, "line": "<UCI moves>", "moves": [UCI…], "loss": win%, "count": n}: the
    line the card judged and how often it was played through. Written at once (the next answer's undo step is not
    touched; the field is hidden)."""
    from . import judged

    data = json.loads(payload)
    note = card.note()
    if judged.FIELD not in note:
        return {"ok": False, "error": "the note has no Judged field"}
    lines = judged.parse(note[judged.FIELD])
    entry = {"moves": [str(m) for m in data["moves"]], "loss": float(data["loss"]), "count": int(data["count"])}
    merged = judged.merge(lines, {str(data["key"]): {str(data["line"]): entry}})
    if merged != lines:
        note[judged.FIELD] = judged.dumps(merged)
        mw.col.update_note(note)
    return {"ok": True}


def _flush_visits(col: Any, card: Any, answered: bool = True) -> bool:
    """Write the card's queued counts into the note's Visits field ({card key: counts}). True when the note
    changed; no reviewer refresh (the field is hidden).

    `answered`: right after the card was answered. The write joins the "Answer Card" undo step, so undoing the
    answer undoes the counts too and the undo history is otherwise unchanged. When something else is the last
    step (another add-on's change), the counts stay queued for the next answer or the profile's close.
    `answered=False`: the profile is closing, and its undo history goes with it: written as they are."""
    if not _pending_visits.get(card.id):
        return False
    status = col.undo_status()
    if answered and status.undo != col.tr.actions_answer_card():
        return False
    pending = _pending_visits.pop(card.id)
    note = card.note()
    if "Visits" not in note:
        return False
    try:
        stored = json.loads(note["Visits"] or "{}")
    except ValueError:
        stored = {}
    if not isinstance(stored, dict):
        stored = {}
    changed = False
    for key, counts in pending.items():
        mine = stored.get(key, {})
        merged = _merge_counts(counts, mine)
        if merged != mine:
            stored[key] = merged
            changed = True
    if not changed:
        return False
    note["Visits"] = json.dumps(stored, separators=(",", ":"))
    col.update_note(note)
    if answered:
        col.merge_undo_entries(status.last_step)
    return True


def _flush_all_visits(col: Any) -> None:
    """The profile is closing: every count still queued (cards left unanswered, the previewer's) is written."""
    from anki.errors import NotFoundError

    for cid in list(_pending_visits):
        try:
            _flush_visits(col, col.get_card(cid), answered=False)
        except NotFoundError:  # the card was deleted meanwhile
            pass
        except Exception:  # the counts stay on this device only
            log.exception("could not save the visits of card %s", cid)
        _pending_visits.pop(cid, None)


def _on_answer(_reviewer: Any, card: Any, _ease: int) -> None:
    try:
        _flush_visits(mw.col, card)
    except Exception:
        log.exception("could not save the visits")


def _on_profile_close() -> None:
    if mw.col is not None:
        _flush_all_visits(mw.col)


def on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith(PREFIX):
        return handled
    if message == "kr:hello":
        from .vendor.knightly import __version__  # the add-on is versioned with the core it bundles

        # `where`: only the reviewer answers a card; a previewer or the card layout window ignores a grade (#94)
        return True, {"kr": 1, "version": __version__, "where": _where(context), "seen": _seen()}
    if message.startswith("kr:seen:"):  # a one-time note was shown: kept by the add-on (the webview forgets)
        return True, _mark_seen(message[len("kr:seen:") :])
    card = _card(context)
    if card is None:
        return handled
    if message.startswith("kr:visits:"):  # which replies this card showed: kept in the note, so it syncs
        try:
            return True, _queue_visits(card, message[len("kr:visits:") :])
        except Exception as e:
            log.exception("could not save the visits")
            return True, {"ok": False, "error": str(e)}
    if message.startswith("kr:judged:"):  # #138: a line the card judged (review notes), kept in the note's Judged field
        try:
            return True, _write_judged(card, message[len("kr:judged:") :])
        except Exception as e:
            log.exception("could not save the judged line")
            return True, {"ok": False, "error": str(e)}
    if message == "kr:dismiss":  # #99: "Don't show this puzzle again" (desktop): suspended, kept, next card
        from . import collection as kc

        try:
            changed = kc.dismiss_note(mw.col, card.nid)
        except Exception as e:
            log.exception("could not dismiss the puzzle")
            tooltip(f"Knightly Review: could not dismiss the puzzle: {e}")
            return True, {"ok": False, "error": str(e)}
        if hasattr(context, "nextCard"):  # the reviewer: go on to the next card
            context.nextCard()
        tooltip("Puzzle dismissed: it won't come back. To undo, remove the tag knightly-dismissed and unsuspend it.")
        return True, {"ok": True, "changed": changed}
    if message.startswith("kr:config:"):
        try:
            cfg = json.loads(message[len("kr:config:") :])
        except ValueError:
            return True, {"ok": False, "error": "invalid JSON"}
        try:
            return True, _save(card, cfg)
        except Exception as e:  # report to the card instead of an error dialog
            log.exception("could not save the settings")
            return True, {"ok": False, "error": str(e)}
    return handled


if gui_hooks is not None:
    gui_hooks.webview_did_receive_js_message.append(on_js_message)
    gui_hooks.reviewer_did_answer_card.append(_on_answer)
    gui_hooks.profile_will_close.append(_on_profile_close)


if mw is not None:  # not when imported by tests
    from . import runner, ui

    runner.setup()
    ui.setup_menu()
