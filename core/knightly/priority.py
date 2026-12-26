"""Which of your mistakes to learn first.

A mistake is worth more when it lost more, when a good move was within your reach, when you made it more often, and when
the game is recent. What it is worth halves every `HALF_LIFE` days: so the order of two mistakes never changes with time,
and a card's position is set once, unless the mistake is made again."""

from __future__ import annotations

import datetime
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass

from . import comments, moveinfo, nags, pgnfiles

HALF_LIFE = 60  # days
MOST = 40.0  # win chance lost: beyond this a mistake teaches no more
REACH = 400  # Lichess rating points above yours at which you can still learn a move
USUAL = {nags.DUBIOUS: 7.0, nags.MISTAKE: 14.0, nags.BLUNDER: 35.0}  # lost, where the file doesn't say
UNEXPECTED, NEAR, FAR, ENGINE, UNKNOWN = 1.0, 0.8, 0.5, 0.25, 0.8
TIMES = 5  # a mistake made more often counts no more

LAST = 900_000  # the position of what can wait; Anki shows the lowest first
SCALE = 4000  # positions for a mistake worth e times as much
BEGIN = datetime.date(2010, 1, 1)


@dataclass(frozen=True)
class Mistake:
    ply: int  # 1 is White's first move
    what: str  # the position and the move: the same mistake in another game has the same
    worth: float  # the logarithm of what it is worth, made once


@dataclass(frozen=True)
class Card:
    id: int
    mistake: Mistake | None  # None: its game doesn't have it any more
    new: bool
    suspended: bool = False


def _lost(comment: str, marks: set[int]) -> float:
    """Files annotated by early versions don't give the number, only the words, or just the mark."""
    info = moveinfo.read(comment)
    if "loss" in info:
        return info["loss"]
    said = re.search(r"\bLoses (\d+)%", comment)
    return float(said[1]) if said else USUAL.get(nags.of(marks), 1.0)


def _within_reach(comment: str) -> float:
    found = comments.expectation(comment)
    if found is None:
        return UNKNOWN
    expected, rating, found_at = found
    if not expected:
        return UNEXPECTED
    if found_at is None:
        return ENGINE
    # Without the gap, the file is from when the comments gave Lichess ratings.
    gap = moveinfo.read(comment).get("gap", found_at - rating)
    return NEAR if gap <= REACH else FAR


def _days(date: str) -> int:
    m = re.fullmatch(r"(\d{4})\.(\d\d)\.(\d\d)", date)
    try:
        return max(0, (datetime.date(*map(int, m.groups())) - BEGIN).days) if m else 0
    except ValueError:
        return 0


def of_game(game: pgnfiles.Mainline, plies: Iterable[int]) -> list[Mistake]:
    """`plies`: those of the mistakes."""
    wanted = set(plies)
    board = game.headers.board()
    age = _days(game.headers.get("Date", "")) * math.log(2) / HALF_LIFE
    out = []
    for i, move in enumerate(game.moves):
        ply = board.ply() + 1
        if ply in wanted:
            lost = _lost(game.comments[i], game.nags[i])
            worth = math.log(min(MOST, max(1.0, lost)) * _within_reach(game.comments[i]))
            out.append(Mistake(ply, f"{board.epd()} {move.uci()}", worth + age))
        board.push(move)
    return out


def positions(cards: Iterable[Card]) -> dict[int, int]:
    """The position of each new card. Of the same mistake made in several games one card comes early, the most recent
    that is not suspended; the others come last, and all of them when one is learned already."""
    same: dict[str, list[Card]] = {}
    out = {}
    for card in cards:
        if card.mistake:
            same.setdefault(card.mistake.what, []).append(card)
        if card.new:
            out[card.id] = LAST
    for group in same.values():
        waiting = [c for c in group if not c.suspended]
        if any(not c.new for c in group) or not waiting:
            continue
        first = max(waiting, key=lambda c: (c.mistake.worth, -c.id))
        worth = first.mistake.worth + math.log(min(TIMES, len(group)))
        out[first.id] = min(LAST - 1, max(1, round(LAST - SCALE * worth)))
    return out
