"""Three ready-made settings profiles (#98): Casual, Serious (the defaults) and Coach. A profile is the values it sets
over the defaults, for the add-on's settings (`config.json`) and the card's settings. Settings are named after the
profile they match, and "Custom" when none does, so changing one value shows Custom rather than hiding it.
"""

from __future__ import annotations

from typing import Any

CASUAL, SERIOUS, COACH, CUSTOM = "Casual", "Serious", "Coach", "Custom"
ORDER = (CASUAL, SERIOUS, COACH)

PROFILES: dict[str, dict[str, dict[str, Any]]] = {
    CASUAL: {
        "config": {"max_puzzles_per_game": 1, "new_card_days": 0.5, "guess_cards": 2},
        "card": {"afterAnswer": "grade", "hints": True, "timed": False},
    },
    SERIOUS: {"config": {}, "card": {}},
    COACH: {
        "config": {
            "max_puzzles_per_game": 6,
            "max_opening_puzzles": -1,
            "max_middlegame_puzzles": -1,
            "max_endgame_puzzles": -1,
            "new_card_days": 2.0,
            "guess_cards": 10,
            "compare_others": True,
            "include_opponent": True,
        },
        "card": {"afterAnswer": "flip", "showClock": True, "evalOnPuzzleFront": True, "strictMate": True},
    },
}


def _keys(part: str) -> set[str]:
    return {k for p in PROFILES.values() for k in p[part]}


def _matches(values: dict[str, Any], defaults: dict[str, Any], name: str, part: str) -> bool:
    """Every key any profile sets has the value `name` gives it (a key `name` leaves out has its default)."""
    want = {**defaults, **PROFILES[name][part]}
    return all(values.get(k, defaults.get(k)) == want.get(k) for k in _keys(part))


def of(
    config: dict[str, Any],
    card: dict[str, Any],
    config_defaults: dict[str, Any],
    card_defaults: dict[str, Any],
) -> str:
    """The profile the settings match (the first in ORDER), or "Custom". The defaults must be the shipped ones
    (the add-on's config.json and the card's own block), never the user's current settings."""
    for name in ORDER:
        if _matches(config, config_defaults, name, "config") and _matches(card, card_defaults, name, "card"):
            return name
    return CUSTOM


def apply(
    config: dict[str, Any],
    card: dict[str, Any],
    name: str,
    defaults: dict[str, Any] | None = None,
    card_defaults: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The settings with profile `name` applied: the keys it sets change, the others are kept. With the shipped
    defaults (`defaults` for the add-on's config, `card_defaults` for the card's), a key the user already changed
    from its default is kept as the user set it."""
    if name not in PROFILES:
        raise ValueError(f"no profile named {name!r}")
    config_part = PROFILES[name]["config"]
    if defaults is not None:
        config_part = {k: v for k, v in config_part.items() if config.get(k, defaults.get(k)) == defaults.get(k)}
    card_part = PROFILES[name]["card"]
    if card_defaults is not None:
        card_part = {k: v for k, v in card_part.items() if card.get(k, card_defaults.get(k)) == card_defaults.get(k)}
    return {**config, **config_part}, {**card, **card_part}
