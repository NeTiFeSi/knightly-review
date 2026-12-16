"""The annotated games in Anki: the note type, and one note per PGN file with a card for each of your mistakes.

Only `anki` (pylib) imports, no Qt, so it can be tested against a temporary collection. The "Knightly Review" note
type of earlier versions, its notes and its media are never touched.
"""

from __future__ import annotations

import html
import io
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from anki.collection import Collection, OpChanges
from anki.consts import MODEL_CLOZE

from .vendor.chess import pgn as chess_pgn
from .vendor.knightly import pgnfiles
from .vendor.knightly.nags import BAD

MODEL = "Knightly Review Games"
FIELDS = ("Key", "Cards", "PGN")
BUNDLE = "_knightly_game.js"
TAG = "knightly"
CARD_DIR = Path(__file__).resolve().parent / "card"

log = logging.getLogger(__name__)


def ensure_installed(col: Collection, card_dir: Path = CARD_DIR) -> dict:
    """Create or update our note type and the card bundle. Returns the note type."""
    bundle = (card_dir / BUNDLE).read_bytes()
    path = Path(col.media.dir()) / BUNDLE
    if not path.exists() or path.read_bytes() != bundle:
        if path.exists():
            col.media.trash_files([BUNDLE])
        col.media.write_data(BUNDLE, bundle)
    front, back, css = ((card_dir / n).read_text(encoding="utf-8") for n in ("front.html", "back.html", "style.css"))
    mm = col.models
    nt = mm.by_name(MODEL)
    if nt is None:
        nt = mm.new(MODEL)
        nt["type"] = MODEL_CLOZE
        for f in FIELDS:
            mm.add_field(nt, mm.new_field(f))
        t = mm.new_template("Mistake")
        t["qfmt"], t["afmt"] = front, back
        mm.add_template(nt, t)
        nt["css"] = css
        mm.add_dict(nt)
        return mm.by_name(MODEL)
    names = [f["name"] for f in nt["flds"]]
    if names != list(FIELDS) or nt.get("type") != MODEL_CLOZE:
        raise RuntimeError(f'the "{MODEL}" note type has unexpected fields {names}; rename it and try again')
    t = nt["tmpls"][0]
    if (t["qfmt"], t["afmt"], nt["css"]) != (front, back, css):
        t["qfmt"], t["afmt"], nt["css"] = front, back, css
        mm.update_dict(nt)
    return nt


def mistakes(text: str, names: Iterable[str]) -> list[int]:
    """The plies (1 = White's first move) of the game's ?!, ? and ?? moves played by one of `names`."""
    game = chess_pgn.read_game(io.StringIO(text))
    if game is None:
        return []
    mine = {n.strip().lower() for n in names if n.strip()}
    sides = {side for side, h in ((True, "White"), (False, "Black")) if game.headers.get(h, "").lower() in mine}
    # A game played out from a position of another one has cards only for what was played out.
    start = game.headers.get("KnightlyFrom", "")
    after = int(start) if start.isdigit() else 0
    return [n.ply() for n in list(game.mainline())[after:] if n.nags & set(BAD) and n.parent.turn() in sides]


def cards_field(plies: Iterable[int]) -> str:
    return " ".join(f"{{{{c{p}::{p}}}}}" for p in plies)


def pgn_field(text: str) -> str:
    return html.escape(text.strip(), quote=False).replace("\n", "<br>")


@dataclass
class Synced:
    changes: OpChanges
    cards: int = 0
    updated: int = 0


def sync(col: Collection, folder: Path, names: Iterable[str], deck: str, card_dir: Path = CARD_DIR) -> Synced:
    """Bring the notes in line with the files of `folder`, as one undo step. A file without a note gets one (if it
    has a mistake of yours); a note whose file changed gets the file's text. Nothing is ever deleted."""
    files = pgnfiles.existing(folder)
    nt = ensure_installed(col, card_dir)
    notes = {}
    for nid in col.find_notes(f'"note:{MODEL}"'):
        note = col.get_note(nid)
        notes[note["Key"]] = note
    step = col.add_custom_undo_entry("Knightly Review: annotated games")
    out = Synced(changes=OpChanges())
    did = None
    changed = []
    for key, path in files.items():
        try:
            text = path.read_text(encoding="utf-8-sig")
            plies = mistakes(text, names)
        except (OSError, UnicodeDecodeError, ValueError):
            log.exception("could not read %s", path)
            continue
        if not plies:
            continue
        cards, pgn = cards_field(plies), pgn_field(text)
        note = notes.get(key)
        if note is None:
            if did is None:
                did = col.decks.id(deck)
            note = col.new_note(nt)
            note["Key"], note["Cards"], note["PGN"] = key, cards, pgn
            note.tags = [TAG]
            col.add_note(note, did)
            out.cards += len(plies)
        elif (note["Cards"], note["PGN"]) != (cards, pgn):
            note["Cards"], note["PGN"] = cards, pgn
            changed.append(note)
            out.updated += 1
    if changed:
        col.update_notes(changed)
    out.changes = col.merge_undo_entries(step)
    return out
