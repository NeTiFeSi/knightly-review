"""The order of the new cards: what teaches most first (`vendor.knightly.priority`), and one card a day of each game.

Anki takes the order from the deck's options, which decks share: ours gets a preset of its own, a copy of the one it
had. That is done once for a deck, so what you change in the preset afterwards stays. Reviews keep Anki's order."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from anki.collection import Collection

from .vendor.knightly import priority

KEY = "knightlyOrder"  # in the collection: {"deck", "preset", "before", "on"}
PRESET = "Knightly Review"
LOWEST_POSITION = 1  # DeckConfig.Config.NewCardGatherPriority
AS_GATHERED = 1  # DeckConfig.Config.NewCardSortOrder


def _use(col: Collection, deck: dict[str, Any], preset: int) -> None:
    deck["conf"] = preset
    col.decks.update_dict(deck)


def set_up(col: Collection, name: str) -> bool:
    """Give the deck `name` its preset, unless it got one before. Returns whether it did."""
    did = col.decks.id_for_name(name)
    deck = did and col.decks.get(did, default=False)
    if not deck or "conf" not in deck:  # a filtered deck has no preset
        return False
    state = col.get_config(KEY) or {}
    if state.get("on") and state["deck"] == did:
        return False
    before = int(deck["conf"])
    if state.get("deck") == did and col.decks.get_config(state["preset"]):  # turned off, and on again
        preset = state["preset"]
    else:
        conf = col.decks.config_dict_for_deck_id(did)
        conf.update(newGatherPriority=LOWEST_POSITION, newSortOrder=AS_GATHERED)
        conf["new"]["bury"] = True
        preset = col.decks.add_config_returning_id(PRESET, conf)
    _use(col, deck, preset)
    col.set_config(KEY, {"deck": did, "preset": preset, "before": before, "on": True})
    return True


def turn_off(col: Collection) -> int | None:
    """Give the deck the preset it had, unless you chose another since. Returns the deck when it was on."""
    state = col.get_config(KEY) or {}
    if not state.get("on"):
        return None
    deck = col.decks.get(state["deck"], default=False)
    if deck and deck.get("conf") == state["preset"]:
        _use(col, deck, state["before"] if col.decks.get_config(state["before"]) else 1)
    col.set_config(KEY, {**state, "on": False})
    return state["deck"] if deck else None


def _cards(col: Collection, mid: int, did: int) -> list[list[int]]:
    """Of the note type `mid` in the deck and its subdecks: id, note, number, type, position. Those in a filtered deck
    are left out, as their position means something else there."""
    dids = ",".join(str(d) for d in col.decks.deck_and_child_ids(did))
    return col.db.all(
        "select c.id, c.nid, c.ord, c.type, c.due from cards c join notes n on n.id = c.nid "
        f"where n.mid = ? and c.odid = 0 and c.did in ({dids}) order by c.nid, c.ord",
        mid,
    )


def _move(col: Collection, due: dict[int, int]) -> None:
    cards = [col.get_card(cid) for cid in due]
    for card in cards:
        card.due = due[card.id]
    if cards:
        col.update_cards(cards)


def by_worth(col: Collection, mid: int, name: str, mistakes: Callable[[int], list[priority.Mistake]]) -> None:
    """Put the new cards of the deck `name` in order. `mistakes`: those of a note."""
    did = col.decks.id_for_name(name)
    if not did:
        return
    known: dict[int, dict[int, priority.Mistake]] = {}
    cards, due = [], {}
    for cid, nid, number, kind, at in _cards(col, mid, did):
        if nid not in known:
            known[nid] = {m.ply: m for m in mistakes(nid)}
        mistake = known[nid].get(number + 1)
        if mistake:
            cards.append((cid, mistake, kind == 0))
            due[cid] = at
    _move(col, {cid: at for cid, at in priority.positions(cards).items() if due[cid] != at})


def by_age(col: Collection, mid: int, did: int) -> None:
    """The order Anki gives cards that are added: by note."""
    due: dict[int, int] = {}
    last, place = None, 0
    for cid, nid, _, kind, at in _cards(col, mid, did):
        if nid != last:
            last, place = nid, place + 1
        if kind == 0 and at != place:
            due[cid] = place
    _move(col, due)
