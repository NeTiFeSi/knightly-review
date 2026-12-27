"""The annotated games in Anki: the note type, and one note per PGN file with a card for each of your mistakes.

Only `anki` (pylib) imports, no Qt, so it can be tested against a temporary collection. The "Knightly Review" note
type of earlier versions, its notes and its media are never touched.
"""

from __future__ import annotations

import html
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from anki.cards import CardId
from anki.collection import AddNoteRequest, Collection, OpChanges
from anki.consts import MODEL_CLOZE
from anki.notes import Note, NoteId

from . import order as new_cards
from .vendor.knightly import pgnfiles, priority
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
        added = mm.by_name(MODEL)
        assert added is not None
        return added
    names = [f["name"] for f in nt["flds"]]
    if names != list(FIELDS) or nt.get("type") != MODEL_CLOZE:
        raise RuntimeError(f'the "{MODEL}" note type has unexpected fields {names}; rename it and try again')
    t = nt["tmpls"][0]
    if (t["qfmt"], t["afmt"], nt["css"]) != (front, back, css):
        t["qfmt"], t["afmt"], nt["css"] = front, back, css
        mm.update_dict(nt)
    return nt


def mistakes(text: str, names: Iterable[str]) -> tuple[list[int], list[int], list[priority.Mistake], range]:
    """The plies (1 = White's first move) of the game's ?!, ? and ?? moves played by one of `names`, and those of the
    moves, by anyone, that lost such a mark because a deeper search found that they hold. Then what the former are
    worth learning, and the plies of the moves added after the game's last one."""
    game = pgnfiles.read_mainline(text)
    if game is None:
        return [], [], [], range(0)
    mine = {n.strip().lower() for n in names if n.strip()}
    sides = {side for side, h in ((True, "White"), (False, "Black")) if game.headers.get(h, "").lower() in mine}
    start = game.headers.board().ply()
    bad = [ply for ply, nags in enumerate(game.nags, start=start + 1) if nags & set(BAD)]
    # White moves at the even plies.
    mine_bad = [p for p in bad if (p % 2 == 1) in sides]
    held = [p for p in (start + 1 + i for i in game.held) if p not in bad]
    end = start + len(game.moves)
    return mine_bad, held, priority.of_game(game, mine_bad), range(end + 1, end + 1 + game.added)


def cards_field(plies: Iterable[int]) -> str:
    return " ".join(f"{{{{c{p}::{p}}}}}" for p in plies)


def _plies(cards: str) -> list[int]:
    """The plies of a Cards field."""
    return [int(p) for p in re.findall(r"\{\{c(\d+)::", cards)]


def pgn_field(text: str) -> str:
    return html.escape(text.strip(), quote=False).replace("\n", "<br>")


def pgn_text(field: str) -> str:
    """The PGN in a note's field. Tags other than line breaks come from editing it by hand."""
    return html.unescape(re.sub(r"<[^>]*>", "", re.sub(r"<br\s*/?>", "\n", field)))


# What each file gave the last time it was read: (mtime, size, your names), and what `_contents` returns. A sync
# follows every annotated game, and reading thousands of files again each time takes long and fills the memory.
Contents = tuple[str, str, list[int], list[priority.Mistake], range]
_read: dict[Path, tuple[tuple, Contents]] = {}


def _contents(path: Path, names: tuple[str, ...]) -> Contents:
    """The note's Cards and PGN fields for `path`, the plies of the mistakes that turned out to hold, and what the others are worth; no Cards for
    a game without a mistake of yours, and no PGN when none turned out to hold either."""
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size, names)
    found = _read.get(path)
    if found and found[0] == stamp:
        return found[1]
    text = path.read_text(encoding="utf-8-sig")
    plies, held, worth, added = mistakes(text, names)
    out = (cards_field(plies), pgn_field(text) if plies or held else "", held, worth, added)
    _read[path] = (stamp, out)
    return out


# The same for the notes whose file is on another computer: (when it was changed, your names), and its mistakes.
_noted: dict[int, tuple[tuple, list[priority.Mistake]]] = {}


def _of_note(note: Note, names: tuple[str, ...]) -> list[priority.Mistake]:
    stamp = (note.mod, names)
    found = _noted.get(note.id)
    if found and found[0] == stamp:
        return found[1]
    try:
        worth = mistakes(pgn_text(note["PGN"]), names)[2]
    except ValueError:  # it can be edited in Anki
        log.warning("could not read the game of note %s", note.id)
        worth = []
    _noted[note.id] = (stamp, worth)
    return worth


@dataclass
class Synced:
    changes: OpChanges
    cards: int = 0
    updated: int = 0
    removed: int = 0  # cards whose mistake turned out to hold
    reordered: bool = False  # whether a deck that had cards got our order of new cards, unasked


def sync(col: Collection, folder: Path, names: Iterable[str], deck: str, card_dir: Path = CARD_DIR) -> Synced:
    """Bring the notes in line with the files of `folder`, as one undo step. A file without a note gets one (if it
    has a mistake of yours); a note whose file changed gets the file's text. The cards of mistakes that the file says
    turned out to hold go (a removal was undone, or made on another computer), and the note with its last one. A mark
    that is missing for another reason takes no card, which would lose its history: the files of another computer may
    be annotated differently, or the player's names be set otherwise. The deck's new cards come in the
    order of what they teach, if wanted (`order.wanted`)."""
    files = pgnfiles.existing(folder)
    nt = ensure_installed(col, card_dir)
    notes = {n["Key"]: n for n in map(col.get_note, col.find_notes(f'"note:{MODEL}"'))}
    out = Synced(changes=OpChanges())
    changed: list[Note] = []
    added: list[Note] = []
    gone: list[CardId] = []
    worth: dict[str, list[priority.Mistake]] = {}  # by the note's key
    names = tuple(sorted(names))
    for key, path in files.items():
        try:
            cards, pgn, held, worth[key], late = _contents(path, names)
        except (OSError, UnicodeDecodeError, ValueError):
            log.exception("could not read %s", path)
            continue
        note = notes.get(key)
        if note is not None and held:
            gone += [c.id for c in note.cards() if c.ord + 1 in held]
        if not cards:
            if note is None or not held:
                continue
            cards = cards_field(p for p in _plies(note["Cards"]) if p not in held)
            if not cards:  # its last card goes, and the note with it
                continue
        if note is not None:  # versions before 0.5 made cards of moves added after the game, which stay
            cards = cards_field(sorted({*_plies(cards), *(p for p in _plies(note["Cards"]) if p in late)}))
        if note is None:
            note = col.new_note(nt)
            note["Key"], note["Cards"], note["PGN"] = key, cards, pgn
            note.tags = [TAG]
            added.append(note)
            out.cards += cards.count("{{c")
        elif (note["Cards"], note["PGN"]) != (cards, pgn):
            note["Cards"], note["PGN"] = cards, pgn
            changed.append(note)
            out.updated += 1
    did = col.decks.id(deck) if added else None
    had = new_cards.has_cards(col, nt["id"], deck)
    unasked, left = new_cards.prepare(col, deck)
    out.reordered = unasked and had
    step = col.add_custom_undo_entry("Knightly Review: annotated games")
    if did:  # in one step: Anki forgets the undo entry to merge into after 30 of them
        col.add_notes([AddNoteRequest(note, did) for note in added])
    if changed:
        col.update_notes(changed)
    if gone:
        out.removed = col.remove_cards_and_orphaned_notes(gone).count
    if left:
        new_cards.by_age(col, nt["id"], left)
    if new_cards.wanted(col):
        by_key = {note.id: worth[note["Key"]] for note in [*notes.values(), *added] if note["Key"] in worth}
        new_cards.by_worth(
            col, nt["id"], deck, lambda nid: by_key[nid] if nid in by_key else _of_note(col.get_note(nid), names)
        )
    out.changes = col.merge_undo_entries(step)
    return out


@dataclass
class Retired:
    changes: OpChanges
    cards: list[CardId]  # those removed
    note: bool = False  # whether the note went with its last card


def retire(col: Collection, nid: NoteId, text: str, plies: Iterable[int], filed: bool = False) -> Retired:
    """The note gets `text`, its game where the moves at `plies` are no longer mistakes: their cards go, and the note
    with its last card, as one undo step. Anki would otherwise keep them as empty cards. `filed`: `text` is in the
    game's PGN file, which the next sync brings to the note; moves without a card (the opponent's) then leave the note
    alone, and add no undo step."""
    note = col.get_note(nid)
    plies = set(plies)
    left = [p for p in _plies(note["Cards"]) if p not in plies]
    gone = [c.id for c in note.cards() if c.ord + 1 in plies or not left]
    if not gone and filed:
        return Retired(changes=OpChanges(), cards=[])
    step = col.add_custom_undo_entry("Knightly Review: a mistake that holds")
    if not left:
        col.remove_notes([note.id])
    else:
        note["Cards"], note["PGN"] = cards_field(left), pgn_field(text)
        col.update_note(note)
        if gone:
            col.remove_cards_and_orphaned_notes(gone)
    return Retired(changes=col.merge_undo_entries(step), cards=gone, note=not left)
