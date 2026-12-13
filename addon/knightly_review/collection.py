"""Everything that touches the Anki collection: note type, media, and the generated notes.

Only `anki` (pylib) imports, no Qt, so it can be tested against a temporary collection.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from anki.collection import Collection, OpChanges, OpChangesWithId
from anki.consts import MODEL_CLOZE

from .config_block import ANSWER_KEYS, BLOCK_RE, parse_block, rewrite, validate
from .vendor.knightly import notes as kn
from .vendor.knightly import trained
from .vendor.knightly.model import NoteSpec
from .vendor.knightly.newcards import Queue

MODEL = "Knightly Review"
FIELDS = (
    "PGN",
    "Cards",
    "Notes",
    "Visits",
    "Trained",
    "Judged",
)  # Visits: which replies each card showed (synced; see __init__.py). Judged: the lines the card judged (judged.py)
TRAINED_KEEP = 5  # the back shows the newest lines of a card's trained events
BUNDLE = "_knightly.js"
MEDIA = (BUNDLE,)  # the card bundle
# The play-out engines (#87): ~39 MB, put in the media only while the note type's settings have playOut on (on by
# default: a new collection gets them when its note type is made). Turning it off later leaves them there.
ENGINE_MEDIA = ("_kr_playout.js", "_kr_sf_lite.js", "_kr_sf_lite.wasm", "_kr_maia3_5m.onnx", "_kr_ort.wasm")
CARD_DIR = Path(__file__).resolve().parent / "card"

log = logging.getLogger(__name__)


def _assets(card_dir: Path = CARD_DIR) -> dict[str, Any]:
    return {
        "media": {name: (card_dir / name).read_bytes() for name in MEDIA if (card_dir / name).exists()},
        "front": (card_dir / "front.html").read_text(encoding="utf-8"),
        "back": (card_dir / "back.html").read_text(encoding="utf-8"),
        "css": (card_dir / "style.css").read_text(encoding="utf-8"),
    }


OLD_DEFAULT_ACCEPT = "acceptNags: [1, 3, 5],"
NEW_DEFAULT_ACCEPT = "acceptNags: [1, 3, 5, 8],"  # $8 (singular move) became an accepted answer


# The defaults that changed, as the block writes them: (now, before).
OLD_DEFAULTS = (
    ("playOut: true,", "playOut: false,"),
    ("afterAnswer: 'grade',", "afterAnswer: 'flip',"),
    ("flipDelay: 800,", "flipDelay: 1200,"),
    ("gradeDelay: 1500,", "gradeDelay: 2500,"),
)


def _keep_config(fresh: str, current: str) -> str:
    """The new template text, with the user's KR_CONFIG block carried over.

    A block still on the old default acceptNags gets the new default, so moves the
    generator marks as singular ($8) keep counting as correct.
    """
    kept = BLOCK_RE.search(current or "")
    if not kept:  # none to keep: the new defaults, but the play-out (#87) and self-grading (#94) only for a note
        # type made now: an existing one keeps what it had before those defaults changed
        if not current:
            return fresh
        for new, old in OLD_DEFAULTS:
            fresh = fresh.replace(new, old)
        return fresh
    block = kept.group(0).replace(OLD_DEFAULT_ACCEPT, NEW_DEFAULT_ACCEPT)
    return BLOCK_RE.sub(lambda _m: block, fresh)


def card_settings(col: Collection) -> dict[str, Any] | None:
    """Every card setting, as the note type's first config block has them (None without the note type)."""
    nt = col.models.by_name(MODEL)
    for tmpl in (nt or {}).get("tmpls", []):
        for side in ("qfmt", "afmt"):
            cfg = parse_block(tmpl[side])
            if cfg is not None:
                return cfg
    return None


def shipped_card_settings(card_dir: Path = CARD_DIR) -> dict[str, Any] | None:
    """The card settings the add-on ships with (its back template's block)."""
    return parse_block((card_dir / "back.html").read_text(encoding="utf-8"))


def answer_settings(col: Collection) -> dict[str, Any] | None:
    """Which answers count, as the note type's templates say (config_block.ANSWER_KEYS); None without the note
    type or its config block."""
    nt = col.models.by_name(MODEL)
    for tmpl in (nt or {}).get("tmpls", []):
        for side in ("qfmt", "afmt"):
            cfg = parse_block(tmpl[side])
            if cfg is not None:
                return {k: cfg[k] for k in ANSWER_KEYS if k in cfg}
    return None


def set_answer_settings(col: Collection, values: dict[str, Any]) -> int:
    """Write which answers count into every config block of the note type, keeping its other settings. Returns
    how many blocks changed (0 when nothing did, or a block is not valid)."""
    return set_card_settings(col, {k: values[k] for k in ANSWER_KEYS if k in values})


def set_card_settings(col: Collection, values: dict[str, Any]) -> int:
    """Write any card settings (#98: a profile's) into every config block of the note type, keeping the others.
    Returns how many blocks changed (0 when nothing did, or a block is not valid)."""
    nt = col.models.by_name(MODEL)
    if not nt or not values:
        return 0
    changed = 0
    for tmpl in nt["tmpls"]:
        for side in ("qfmt", "afmt"):
            cfg = parse_block(tmpl[side])
            if cfg is None:
                continue
            new = {**cfg, **values}
            if new == cfg or validate(new):
                continue
            tmpl[side], n = rewrite(tmpl[side], new)
            changed += n
    if changed:
        col.models.update_dict(nt)
    return changed


def _write_media(col: Collection, files: dict[str, bytes]) -> list[str]:
    """Write `files` into the collection media where they differ. Returns what changed."""
    media, changes = col.media, []
    for fname, data in files.items():
        path = Path(media.dir()) / fname
        if path.exists() and path.stat().st_size == len(data) and path.read_bytes() == data:
            continue
        if path.exists():
            media.trash_files([fname])  # write_data would otherwise rename instead of replacing
        name = media.write_data(fname, data)
        if name != fname:
            raise RuntimeError(f"could not write {fname} (Anki saved it as {name})")
        changes.append(f"{fname} updated")
    return changes


def play_out_on(col: Collection) -> bool:
    """Whether the settings (a template's config block) of any note type turn the play-out on: not only the one
    named MODEL, since a card saves into its own note type, which may be a renamed or imported copy."""
    for nt in col.models.all():
        for tmpl in nt.get("tmpls", []):
            for side in ("qfmt", "afmt"):
                cfg = parse_block(tmpl.get(side, ""))
                if cfg and cfg.get("playOut") is True:
                    return True
    return False


def new_notes_play_out(col: Collection, card_dir: Path = CARD_DIR) -> bool:
    """Whether the note type the update writes new notes into (MODEL) plays them out (#87): then they need no
    solution trees. Unlike `play_out_on`, only that note type counts: an imported copy with the play-out on
    doesn't take the trees from the main one's notes. Before it is made, the add-on's templates (what it will be
    made from) say. An add-on without the engines can't play out: trees then.

    Whether this media holds the engines right now doesn't count: they come late with a media sync, are replaced
    file by file, and a profile's media is not another's; trees that came and went with it would rebuild every
    play-out note. A copy that fails is tried again at every start and every write of notes (and logged)."""
    if not all((card_dir / n).exists() for n in ENGINE_MEDIA):
        return False
    nt = col.models.by_name(MODEL)
    if not nt:
        try:  # made from these, with a renamed copy's settings if there is one (as ensure_installed does)
            sides = [_keep_config((card_dir / "front.html").read_text(encoding="utf-8"), _settings_template(col))]
        except OSError:
            return False
    else:
        sides = [tmpl.get(side, "") for tmpl in nt.get("tmpls", []) for side in ("qfmt", "afmt")]
    return any((parse_block(t) or {}).get("playOut") is True for t in sides)


# Which engine files were last found equal to the media copy, by size and mtime of both: a start of Anki or a
# settings save then checks ~39 MB with a few stat() calls instead of reading it all. It lives in the add-on's card
# folder, which an update or a build replaces, so a new add-on always compares again. The folder is shared by every
# profile, so the stamps are kept per media folder: switching profiles doesn't make the other one compare again.
ENGINE_STAMP = ".engines_stamp.json"


def _stamp(src: Path, dst: Path) -> list[int]:
    a, b = src.stat(), dst.stat()
    return [a.st_size, a.st_mtime_ns, b.st_size, b.st_mtime_ns]


def ensure_engines(col: Collection, card_dir: Path = CARD_DIR) -> list[str]:
    """Put the play-out engines in the media when the settings turn the play-out on. Returns what changed."""
    if not play_out_on(col):
        return []
    missing = [n for n in ENGINE_MEDIA if not (card_dir / n).exists()]
    if missing:
        raise RuntimeError("the add-on lacks the play-out files: " + ", ".join(missing))
    media = Path(col.media.dir())
    stamp_path = card_dir / ENGINE_STAMP
    try:
        stamps = json.loads(stamp_path.read_text())
        if not isinstance(stamps, dict):
            stamps = {}
    except (OSError, ValueError):
        stamps = {}
    mine = stamps.get(str(media))
    if not isinstance(mine, dict):
        mine = {}
    stale = [n for n in ENGINE_MEDIA if not (media / n).exists() or mine.get(n) != _stamp(card_dir / n, media / n)]
    if not stale:
        return []
    changes = _write_media(col, {n: (card_dir / n).read_bytes() for n in stale})
    try:
        stamps[str(media)] = {n: _stamp(card_dir / n, media / n) for n in ENGINE_MEDIA}
        stamp_path.write_text(json.dumps(stamps))
    except OSError:
        pass  # a read-only add-on folder: compare in full next time
    return changes


def ensure_installed(col: Collection, card_dir: Path = CARD_DIR) -> list[str]:
    """Create or update the note type and the card bundle. Returns what changed, for the log."""
    a = _assets(card_dir)
    changes = []

    if BUNDLE not in a["media"]:
        raise RuntimeError(f"{BUNDLE} is missing from the add-on")
    changes += _write_media(col, a["media"])

    mm = col.models
    nt = mm.by_name(MODEL)
    if nt is None:
        nt = mm.new(MODEL)
        nt["type"] = MODEL_CLOZE
        for f in FIELDS:
            mm.add_field(nt, mm.new_field(f))
        t = mm.new_template("Puzzle")
        # A copy under another name (the user renamed ours) gives its settings: the play-out stays as they chose.
        kept = _settings_template(col)
        t["qfmt"], t["afmt"] = _keep_config(a["front"], kept), _keep_config(a["back"], kept)
        mm.add_template(nt, t)
        nt["css"] = a["css"]
        mm.add_dict(nt)
        changes.append("note type created")
        if all((card_dir / n).exists() for n in ENGINE_MEDIA):  # without them (a dev build) the trees stay
            changes += _engines(col, card_dir)  # the play-out is on by default (#87): its engines from the start
        return changes

    names = [f["name"] for f in nt["flds"]]
    if names[:3] != list(FIELDS[:3]) or nt.get("type") != MODEL_CLOZE:
        raise RuntimeError(f'the "{MODEL}" note type has unexpected fields {names}; rename it and try again')
    dirty = False
    if "Visits" not in names:  # added in a later version: the templates below read it
        mm.add_field(nt, mm.new_field("Visits"))
        dirty = True
        changes.append("Visits field added")
    if "Trained" not in names:  # #97: the card's back shows what came up again in a game
        mm.add_field(nt, mm.new_field("Trained"))
        dirty = True
        changes.append("Trained field added")
    if "Judged" not in names:  # #138: the lines the card judged in a review note (judged.py)
        mm.add_field(nt, mm.new_field("Judged"))
        dirty = True
        changes.append("Judged field added")
    for t in nt["tmpls"]:
        for side, fresh in (("qfmt", a["front"]), ("afmt", a["back"])):
            new = _keep_config(fresh, t[side])
            if new != t[side]:
                t[side] = new
                dirty = True
    if nt["css"] != a["css"]:
        nt["css"] = a["css"]
        dirty = True
    if dirty:
        mm.update_dict(nt)
        changes.append("note type updated (your card settings kept)")
    return changes + _engines(col, card_dir)


def _settings_template(col: Collection) -> str:
    """The front of the copy of our note type (same fields and loader: a renamed one) changed last that has a
    card settings block, or "": none. Its block goes on both sides."""
    best, mod = "", -1
    for nt in col.models.all():
        if [f["name"] for f in nt.get("flds", [])][:3] != list(FIELDS[:3]) or nt.get("type") != MODEL_CLOZE:
            continue
        for tmpl in nt.get("tmpls", []):
            q = tmpl.get("qfmt", "")
            if BUNDLE in q and parse_block(q) is not None and nt.get("mod", 0) > mod:
                best, mod = q, nt.get("mod", 0)
                break
    return best


def _engines(col: Collection, card_dir: Path) -> list[str]:
    """`ensure_engines`, whose failure must not stop the rest: the outbox writes its notes after this."""
    try:
        changes = ensure_engines(col, card_dir)
    except Exception as e:
        msg = str(e)
        if msg in _engine_errors:  # reported once (log and changes) until it works: it comes back at every start
            return []
        _engine_errors.add(msg)
        log.exception("could not put the play-out engines in the media")
        return [f"play-out engines not in the media ({e})"]
    _engine_errors.clear()
    return changes


_engine_errors: set[str] = set()


def forget_engine_errors() -> None:
    _engine_errors.clear()


def key_from_tags(tags: list[str]) -> str | None:
    return kn.key_from_tags(tags)


def existing_notes(col: Collection) -> dict[str, str]:
    """Knightly notes in the collection: note key → PGN. A puzzle note has its own key (see notes.key_from_tags);
    a note from an earlier version (one per game, opening or motif) is listed as `legacy:<id>`, so the
    positions on its cards are never offered again."""
    out: dict[str, str] = {}
    for nid in col.find_notes(f'"note:{MODEL}" "tag:{kn.NOTE_TAG}"'):
        note = col.get_note(nid)
        out[key_from_tags(note.tags) or f"legacy:{nid}"] = kn.field_to_pgn(note["PGN"])
    return out


REPEATED_TAG = "knightly-repeated"  # not a knightly:: tag, so a note's update does not remove it


def trained_cards(col: Collection) -> list[trained.Card]:
    """The cards of the puzzle notes, with the time of their first review (the collection's revlog)."""
    out: list[trained.Card] = []
    for nid in col.find_notes(f'"note:{MODEL}" "tag:{kn.NOTE_TAG}"'):
        note = col.get_note(nid)
        key = kn.key_from_tags(note.tags)
        if key is None or not key.startswith("puzzle:"):
            continue
        try:
            out += _note_cards(col, nid, key, note)
        except Exception:  # one odd note must not stop the check of every game
            log.exception("could not read the trained cards of note %s", nid)
    return out


def _note_cards(col: Collection, nid: int, key: str, note: Any) -> list[trained.Card]:
    # A cloze card's ord is its cloze number minus one: the first review of each position's own card.
    firsts = {
        ord_ + 1: t / 1000
        for ord_, t in col.db.all(
            "SELECT c.ord, MIN(r.id) FROM revlog r JOIN cards c ON c.id = r.cid WHERE c.nid = ? GROUP BY c.ord",
            nid,
        )
    }
    return trained.cards_of_note(key, kn.field_to_pgn(note["PGN"]), firsts)


def add_trained_lines(col: Collection, lines: dict[str, list[str]]) -> None:
    """Append each card's new lines to its Trained field (the newest TRAINED_KEEP are kept)."""
    for key, new in lines.items():
        for nid in col.find_notes(f'"note:{MODEL}" "tag:{kn.note_key_tag(key)}"'):
            note = col.get_note(nid)
            old = [x for x in note["Trained"].split("<br>") if x]
            note["Trained"] = "<br>".join((old + new)[-TRAINED_KEEP:])
            col.update_note(note)


DISMISSED_TAG = "knightly-dismissed"  # set by "Don't show this puzzle again" on a card (#99); kept by updates


def dismissed_keys(col: Collection) -> set[str]:
    """The keys of the puzzle notes dismissed on a card."""
    out: set[str] = set()
    for nid in col.find_notes(f'"note:{MODEL}" "tag:{DISMISSED_TAG}"'):
        key = kn.key_from_tags(col.get_note(nid).tags)
        if key is not None:
            out.add(key)
    return out


def dismiss_note(col: Collection, nid: int) -> bool:
    """Suspend the note's cards and tag it dismissed: it stays (never made again) and stops counting toward its
    game's limit. Pressed again, it suspends what was unsuspended since (and changes nothing else). Undo: remove
    the tag and unsuspend it in the browser. Returns whether anything changed."""
    note = col.get_note(nid)
    changed = False
    if not note.has_tag(DISMISSED_TAG):
        note.add_tag(DISMISSED_TAG)
        col.update_note(note)
        changed = True
    cids = col.find_cards(f"-is:suspended nid:{nid}")
    if cids:
        col.sched.suspend_cards(cids)
        changed = True
    return changed


def tag_repeated(col: Collection, keys: set[str]) -> None:
    """Tag the notes of `keys` (the cards whose punished mistake came back in a game), once each."""
    for key in keys:
        for nid in col.find_notes(f'"note:{MODEL}" "tag:{kn.note_key_tag(key)}"'):
            note = col.get_note(nid)
            if not note.has_tag(REPEATED_TAG):
                note.add_tag(REPEATED_TAG)
                col.update_note(note)


def _write_note(col: Collection, nt: Any, did: int, spec: NoteSpec) -> None:
    """Add the note of `spec`, or update the one with its key."""
    nids = col.find_notes(f'"note:{MODEL}" "tag:{kn.note_key_tag(spec.key)}"')
    note = col.get_note(nids[0]) if nids else col.new_note(nt)
    note["PGN"] = kn.pgn_to_field(spec.pgn)
    note["Cards"] = spec.cards
    note["Notes"] = spec.notes
    # The generated tags are replaced (the user's own are kept), unless the note keeps its own (`spec.retag`).
    if spec.retag or not nids:
        for t in [t for t in note.tags if t.lower().startswith(f"{kn.NOTE_TAG}::") and t not in spec.tags]:
            note.remove_tag(t)
        for t in spec.tags:
            if not note.has_tag(t):
                note.add_tag(t)
    if nids:
        col.update_note(note)
    else:
        col.add_note(note, did)


def note_ids(col: Collection, keys: list[str]) -> list[int]:
    """The ids of the notes with these keys (as `existing_notes` gives them: `legacy:<id>` for older notes)."""
    out: list[int] = []
    for key in keys:
        if key.startswith("legacy:"):
            out.append(int(key.split(":", 1)[1]))
        else:
            out += col.find_notes(f'"note:{MODEL}" "tag:{kn.note_key_tag(key)}"')
    return out


def suspend_notes(col: Collection, keys: list[str]) -> int:
    """Suspend the cards of these notes that aren't suspended yet. Returns how many were suspended."""
    nids = note_ids(col, keys)
    if not nids:
        return 0
    cids = col.find_cards(f"-is:suspended nid:{','.join(map(str, nids))}")
    if cids:
        col.sched.suspend_cards(cids)
    return len(cids)


def _note_type(col: Collection) -> Any:
    nt = col.models.by_name(MODEL)
    if nt is None:
        raise RuntimeError(f'note type "{MODEL}" is missing')
    return nt


UNDO_NAME = "Knightly Review: new cards"


class RunWriter:
    """Writes the notes of one update run as they are built, and ends up as one undo step.

    `add` and `finish` run on the main thread. Anki's merge takes in every undo entry since the first
    write, so if the user did something undoable meanwhile (answered a card, edited a note) the entries
    stay separate rather than swallow that.
    """

    def __init__(self, col: Collection, deck: str) -> None:
        self.col = col
        self.nt = _note_type(col)
        self.did = col.decks.id(deck or MODEL)
        self.pos: int | None = None
        self.last = 0
        self.clean = True
        self.written = 0
        self.suspended = 0

    def _check(self) -> None:
        if self.pos is not None and self.col.undo_status().last_step != self.last:
            self.clean = False

    def _begin(self) -> None:
        if self.pos is None:
            self.pos = self.col.add_custom_undo_entry(UNDO_NAME)
        else:
            self._check()

    def add(self, spec: NoteSpec) -> None:
        self._begin()
        _write_note(self.col, self.nt, self.did, spec)
        self.last = self.col.undo_status().last_step
        self.written += 1

    def suspend(self, keys: list[str]) -> None:
        """Suspend the cards of the notes this version can no longer maintain, in the run's undo step."""
        if not note_ids(self.col, keys):
            return
        self._begin()
        self.suspended += suspend_notes(self.col, keys)
        self.last = self.col.undo_status().last_step

    @property
    def touched(self) -> bool:
        return self.pos is not None

    def finish(self) -> OpChanges:
        """Merge the run's undo entries into one step."""
        self._check()
        if self.pos is not None and self.clean:
            return self.col.merge_undo_entries(self.pos)
        return OpChanges()


def apply_notes(col: Collection, specs: list[NoteSpec], deck: str) -> OpChanges:
    """Add new notes and update changed ones, as one undoable step."""
    nt = _note_type(col)
    did = col.decks.id(deck or MODEL)
    pos = col.add_custom_undo_entry(UNDO_NAME)
    for spec in specs:
        _write_note(col, nt, did, spec)
    return col.merge_undo_entries(pos)


def sibling_bury_hint(col: Collection, deck: str, new_cards: int, notes: int) -> str | None:
    """A note for the update summary when "Bury new siblings" will hide some of the new cards today.

    The two cards of a puzzle note are siblings, so with that deck option on,
    Anki shows only one of them per day: `new_cards` cards in `notes` notes show as `notes`.
    """
    if notes <= 0 or new_cards <= notes:
        return None
    did = col.decks.id_for_name(deck or MODEL)
    if not did or not col.decks.config_dict_for_deck_id(did)["new"].get("bury"):
        return None
    return (
        f"{new_cards} new cards are in {notes} note{'s' if notes != 1 else ''}, and the deck option "
        f'"Bury new siblings" shows only one card per note a day. Turn it off to study them all today.'
    )


def new_queue(col: Collection, deck: str) -> Queue:
    """The deck's queue of new cards (`newcards.py`): its new cards per day today (the deck's own limit, for today
    or for good, else its options'), the new cards studied in it today, and its new cards not studied yet (not
    suspended or buried). A deck not made yet has the default options and nothing in it."""
    did = col.decks.id_for_name(deck or MODEL)
    if not did:
        return Queue(per_day=int(col.decks.config_dict_for_deck_id(1)["new"]["perDay"]), studied=0, waiting=0)
    d = col.decks.get(did) or {}
    today = col.sched.today
    per_day = int(col.decks.config_dict_for_deck_id(did)["new"]["perDay"])
    limit_today = d.get("newLimitToday") or {}
    if limit_today.get("today") == today:
        per_day = int(limit_today["limit"])
    elif d.get("newLimit") is not None:
        per_day = int(d["newLimit"])
    day, n = (d.get("newToday") or [0, 0])[:2]
    waiting = len(col.find_cards(f"did:{did} is:new -is:suspended -is:buried"))
    return Queue(per_day=per_day, studied=int(n) if day == today else 0, waiting=waiting)


SAMPLE_DECK = "Knightly Review (sample)"
SAMPLE_TAG = "knightly-sample"  # not under `knightly::` (and no `_`, a wildcard in searches): the updates never see these notes (existing_notes, …)
SAMPLES = Path(__file__).resolve().parent / "samples.json"


def has_samples(col: Collection) -> bool:
    return bool(col.find_notes(f'"note:{MODEL}" "tag:{SAMPLE_TAG}"'))


def add_samples(col: Collection, path: Path = SAMPLES, card_dir: Path = CARD_DIR) -> OpChangesWithId:
    """The sample puzzles (#92: something to play while the first update runs), in their own deck, as one undo
    step: the ones missing are added, the others left as they are. Returns the changes and the deck's id."""
    ensure_installed(col, card_dir)  # (a note type made here stays: the updates need it too)
    nt = _note_type(col)
    missing = [
        s
        for s in json.loads(path.read_text(encoding="utf-8"))
        if not col.find_notes(f'"note:{MODEL}" "tag:{SAMPLE_TAG}::{s["key"]}"')
    ]
    if not missing:  # (a deck the user deleted is not made again: 0, nothing to open)
        return OpChangesWithId(changes=OpChanges(), id=col.decks.id_for_name(SAMPLE_DECK) or 0)
    pos = col.add_custom_undo_entry("Knightly Review: sample puzzles")  # the deck too: an undo takes it away
    did = col.decks.id(SAMPLE_DECK)
    for s in missing:
        tag = f"{SAMPLE_TAG}::{s['key']}"
        note = col.new_note(nt)
        note["PGN"] = kn.pgn_to_field(s["pgn"])
        note["Cards"] = s["cards"]
        note["Notes"] = s["notes"]
        note.tags = [SAMPLE_TAG, tag]
        col.add_note(note, did)
    return OpChangesWithId(changes=col.merge_undo_entries(pos), id=did)


def count_notes(col: Collection) -> int:
    return len(col.find_notes(f'"note:{MODEL}" "tag:{kn.NOTE_TAG}"'))
