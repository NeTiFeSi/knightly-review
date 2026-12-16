"""Stockfish and Maia-3 behind the back of a card: the card asks through `pycmd`, the game grows, and the file and the
note get the new PGN."""

from __future__ import annotations

import html
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from aqt import gui_hooks, mw
from aqt.reviewer import Reviewer

from . import collection as kc
from . import settings
from .vendor.knightly import explore, pgnfiles

log = logging.getLogger(__name__)

PREFIX = "knightly:"
_busy = False


def _ours(card: Any) -> bool:
    return card is not None and card.note_type()["name"] == kc.MODEL


def _field_text(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]*>", "", re.sub(r"<br\s*/?>", "\n", value)))


def _reply(data: dict[str, Any]) -> None:
    if mw.reviewer and mw.reviewer.web:
        mw.reviewer.web.eval(f"window.KnightlyGame && window.KnightlyGame.expanded({json.dumps(data)})")


def _start(request: str) -> None:
    global _busy
    card = mw.reviewer.card
    if not _ours(card):
        return
    if _busy:
        return _reply({"error": "Still working on the last request. Try again in a moment."})
    opts = settings.options()
    if not (opts.stockfish_path and opts.maia_model):
        return _reply({"error": "Set up Stockfish and Maia-3 in Tools → Knightly Review → Settings."})
    req = json.loads(request)
    note = card.note()
    nid, key = note.id, note["Key"]
    path = pgnfiles.existing(Path(opts.pgn_dir).expanduser()).get(key)
    stored = _field_text(note["PGN"])

    def work() -> tuple[str, list[str]]:
        text = path.read_text(encoding="utf-8-sig") if path else stored
        source = key.split("-", 1)[0]
        new, shown = explore.expand(text, source, req["path"], req["action"], req.get("move", ""), opts)
        if path and new != text:
            tmp = path.with_suffix(".pgn.tmp")
            tmp.write_text(new, encoding="utf-8")
            os.replace(tmp, path)
        return new, shown

    def done(future: Any) -> None:
        global _busy
        _busy = False
        try:
            new, shown = future.result()
        except Exception as e:
            log.exception("expanding %s failed", key)
            return _reply({"error": f"Could not expand: {e}"})
        if mw.col is None:
            return
        fresh = mw.col.get_note(nid)
        fresh["PGN"] = kc.pgn_field(new)
        # Not as a CollectionOp: the reviewer would answer the change by going back to the front.
        mw.col.update_note(fresh)
        current = mw.reviewer.card
        if current is not None and current.nid == nid:
            current.load()
            _reply({"pgn": new, "path": shown})

    _busy = True
    mw.taskman.run_in_background(work, done, uses_collection=False)


def _on_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not message.startswith(PREFIX) or not isinstance(context, Reviewer):
        return handled
    _start(message[len(PREFIX) :])
    return (True, None)


def _on_card_html(text: str, card: Any, kind: str) -> str:
    if kind.startswith("review") and _ours(card):
        return "<script>window.KnightlyDesktop = true;</script>" + text
    return text


def setup() -> None:
    gui_hooks.webview_did_receive_js_message.append(_on_message)
    gui_hooks.card_will_show.append(_on_card_html)
