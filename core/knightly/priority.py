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

import chess

from . import comments, moveinfo, pgnfiles

HALF_LIFE = 60  # days
MOST = 40.0  # win chance lost: beyond this a mistake teaches no more
REACH = 400  # rating points above yours at which you can still learn a move
UNEXPECTED, NEAR, FAR, ENGINE, UNKNOWN = 1.0, 0.8, 0.5, 0.25, 0.8
TIMES = 5  # a mistake made more often counts no more

LAST = 900_000  # the position of a mistake you have a card for already; Anki shows the lowest first
SCALE = 4000  # positions for a mistake worth e times as much
BEGIN = datetime.date(2010, 1, 1)


@dataclass(frozen=True)
class Mistake:
    ply: int  # 1 is White's first move
    what: str  # the position and the move: the same mistake in another game has the same
    worth: float  # the logarithm of what it is worth, made once


def _within_reach(comment: str) -> float:
    found = comments.expectation(comment)
    if found is None:
        return UNKNOWN
    expected, rating, found_at = found
    if not expected:
        return UNEXPECTED
    if found_at is None:
        return ENGINE
    return NEAR if found_at <= rating + REACH else FAR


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
            lost = moveinfo.read(game.comments[i]).get("loss", 0.0)
            worth = math.log(min(MOST, max(1.0, lost)) * _within_reach(game.comments[i]))
            out.append(Mistake(ply, f"{board.epd()} {chess.Move.uci(move)}", worth + age))
        board.push(move)
    return out


def positions(cards: Iterable[tuple[int, Mistake, bool]]) -> dict[int, int]:
    """The position of each new card. `cards`: the id, the mistake, and whether the card is still new. Of the same
    mistake made in several games one card comes early, the most recent; the others come last, and all of them when
    one is learned already."""
    same: dict[str, list[tuple[int, Mistake, bool]]] = {}
    for card in cards:
        same.setdefault(card[1].what, []).append(card)
    out = {}
    for group in same.values():
        new = sorted((c for c in group if c[2]), key=lambda c: (-c[1].worth, c[0]))
        for i, (cid, mistake, _) in enumerate(new):
            if i or len(new) < len(group):
                out[cid] = LAST
            else:
                worth = mistake.worth + math.log(min(TIMES, len(group)))
                out[cid] = min(LAST - 1, max(1, round(LAST - SCALE * worth)))
    return out
