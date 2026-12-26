"""From which rating on Maia-3 expects a move most: what the card's "Played like a 1900!" says."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence

import chess

from . import nags

TOP_RATING = 2600  # as far up as Maia-3 is asked who would find a move
STEP = 100

NOBODY = 0  # no player finds the move: at every rating Maia-3 gives it under 10 %
NOTHING = -1  # nothing to say: the player's own rating finds it, or it is never the likeliest but not rare either

Policy = Sequence[tuple[chess.Move, float]]  # most likely first
Scale = Callable[[float], float]


def above(rating: int) -> Iterator[int]:
    """The ratings above `rating` to ask Maia-3 for."""
    return iter(range(rating + STEP, TOP_RATING + 1, STEP))


def shown(found: int, rating: int, scale: Scale) -> int:
    """`found` as a round number on the game's scale, above the player's own there."""
    return max(round(scale(found) / STEP), int(scale(rating) // STEP) + 1) * STEP


def found_from(
    policy: Callable[[int], Policy], moves: Sequence[chess.Move], rating: int, scale: Scale = float
) -> dict[chess.Move, int]:
    """For each of `moves`, the lowest rating above `rating`, the player's, at which it is the likeliest move of the
    position, `NOBODY` or `NOTHING`. `policy(r)`: Maia-3's for a player rated `r`. `scale`: how a rating of Maia-3's,
    which are Lichess's, reads where the game was played."""
    own = policy(rating)
    left = [m for m in moves if not own or m != own[0][0]]
    out = dict.fromkeys(moves, NOTHING)
    most = {m: p for m, p in own if m in left}
    for r in above(rating):
        if not left:
            break
        there = policy(r)
        for m, p in there:
            if m in left:
                most[m] = max(most.get(m, 0.0), p)
        if there[0][0] in left:
            out[there[0][0]] = shown(r, rating, scale)
            left.remove(there[0][0])
    for m in left:
        if most.get(m, 0.0) < nags.RARE:
            out[m] = NOBODY
    return out
