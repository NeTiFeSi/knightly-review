"""The order of the new cards: what teaches most first (`vendor.knightly.priority`), and one card a day of each game.

Anki takes the order from the options of the deck you study, which decks share: ours gets a preset of its own, a copy of
the one it had. That is done once, so what you change in the preset afterwards stays. Reviews keep Anki's order. The
choice is kept in the collection, as the preset is, so that your computers agree."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from anki.cards import CardId
from anki.collection import Collection
from anki.decks import DeckId
from anki.notes import NoteId

from .vendor.knightly import priority

KEY = "knightlyOrder"  # in the collection: {"wanted", "on", "deck", "preset", "before"}
PRESET = "Knightly Review"
LOWEST_POSITION = 1  # DeckConfig.Config.NewCardGatherPriority
AS_GATHERED = 1  # DeckConfig.Config.NewCardSortOrder


def _state(col: Collection) -> dict[str, Any]:
    return col.get_config(KEY) or {}


def wanted(col: Collection) -> bool:
    return bool(_state(col).get("wanted", True))


def choose(col: Collection, on: bool) -> None:
    """What the next sync brings about."""
    if on != wanted(col):
        col.set_config(KEY, {**_state(col), "wanted": on})


def _exists(col: Collection, preset: int | None) -> bool:
    return any(int(c["id"]) == preset for c in col.decks.all_config())  # `get_config` gives the default for a lost one


def _use(col: Collection, deck: dict[str, Any], preset: int) -> None:
    deck["conf"] = preset
    col.decks.save(deck)
    # `KEY` would not be undone with the deck. Anki forgets the steps to undo when a preset is written.
    col.decks.update_config(col.decks.config_dict_for_deck_id(deck["id"]))


def _set_up(col: Collection, did: DeckId) -> bool:
    deck = col.decks.get(did, default=False)
    if not deck or "conf" not in deck:  # a filtered deck has no preset
        return False
    state = _state(col)
    preset: Any = state.get("preset")
    before = int(deck["conf"])
    if not _exists(col, preset):
        conf = col.decks.config_dict_for_deck_id(did)
        conf.update(newGatherPriority=LOWEST_POSITION, newSortOrder=AS_GATHERED)
        conf["new"]["bury"] = True
        preset = col.decks.add_config_returning_id(PRESET, conf)
    if before != preset:
        _use(col, deck, preset)
    col.set_config(KEY, {**state, "on": True, "deck": did, "preset": preset, "before": before})
    return True


def _turn_off(col: Collection) -> DeckId | None:
    """Give the deck the preset it had, unless you chose another since. Returns the deck."""
    state = _state(col)
    deck = col.decks.get(state["deck"], default=False)
    if deck and deck.get("conf") == state["preset"]:
        _use(col, deck, state["before"] if _exists(col, state["before"]) else 1)
    col.set_config(KEY, {**state, "on": False})
    return state["deck"] if deck else None


def prepare(col: Collection, name: str) -> tuple[bool, DeckId | None]:
    """Bring the options in line with what is wanted for the deck `name`. Returns whether that deck was given our order
    now without the user having asked for it, and the deck that no longer has it. It is no step to undo, and ends those before it when it changes anything."""
    state, did = _state(col), col.decks.id_for_name(name)
    left = None
    if state.get("on") and (not wanted(col) or (did and state["deck"] != did)):
        left = _turn_off(col)
        state = _state(col)
    if not wanted(col) or not did or state.get("on"):
        return False, left
    unasked = "wanted" not in state and "preset" not in state
    return _set_up(col, did) and unasked, left


def has_cards(col: Collection, mid: int, name: str) -> bool:
    did = col.decks.id_for_name(name)
    return bool(did and _cards(col, mid, did))


def _cards(col: Collection, mid: int, did: DeckId) -> Sequence[Sequence[int]]:
    """Of the note type `mid` in the deck and its subdecks: id, note, number, type, queue, position, and the deck of
    those that are in a filtered one for now."""
    dids = ",".join(str(d) for d in col.decks.deck_and_child_ids(did))
    assert col.db is not None
    return col.db.all(
        "select c.id, c.nid, c.ord, c.type, c.queue, c.due, c.odid from cards c join notes n on n.id = c.nid "
        f"where n.mid = ? and (c.did in ({dids}) or c.odid in ({dids})) order by c.nid, c.ord",
        mid,
    )


def _move(col: Collection, due: dict[int, int]) -> None:
    cards = [col.get_card(CardId(cid)) for cid in due]
    for card in cards:
        card.due = due[card.id]
    if cards:
        col.update_cards(cards)


def by_worth(col: Collection, mid: int, name: str, mistakes: Callable[[NoteId], list[priority.Mistake]]) -> None:
    """Put the new cards of the deck `name` in order. `mistakes`: those of a note."""
    did = col.decks.id_for_name(name)
    if not did:
        return
    known: dict[int, dict[int, priority.Mistake]] = {}
    cards, due = [], {}
    for cid, nid, number, kind, queue, at, filtered in _cards(col, mid, did):
        if nid not in known:
            known[nid] = {m.ply: m for m in mistakes(NoteId(nid))}
        cards.append(priority.Card(cid, known[nid].get(number + 1), new=kind == 0, suspended=queue == -1))
        if not filtered:  # there the position means something else
            due[cid] = at
    _move(col, {cid: at for cid, at in priority.positions(cards).items() if due.get(cid, at) != at})


def by_age(col: Collection, mid: int, did: DeckId) -> None:
    """The order Anki gives cards that are added: by note."""
    due: dict[int, int] = {}
    last, place = None, 0
    for cid, nid, _, kind, _, at, filtered in _cards(col, mid, did):
        if nid != last:
            last, place = nid, place + 1
        if kind == 0 and not filtered and at != place:
            due[cid] = place
    _move(col, due)
