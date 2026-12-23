"""The NAG of a move. Pure rules: the evaluations and probabilities come in.

Basic, by the mover's loss of expected score against the best move:
  ?!  5 to under 10, or a longer path to a forced mate
  ?   10 to 20, or a forced mate lost
  ??  over 20 (also when a forced mate is lost)
  !   within 2, when not every legal move is
Refined, in this order of priority:
  !!  a □ that Maia-3 gives under 10 % at the mover's rating
  □   the only move within 2; every other legal move loses 10 or more
  !?  loses at most 5, and ? / ?? replies hold over half of Maia-3's probability for the opponent
"""

from __future__ import annotations

from collections.abc import Iterable

import chess

from .winpct import Eval

GOOD, MISTAKE, BRILLIANT, BLUNDER, INTERESTING, DUBIOUS, ONLY = 1, 2, 3, 4, 5, 6, 7
BAD = frozenset({DUBIOUS, MISTAKE, BLUNDER})
SYMBOL = {GOOD: "!", MISTAKE: "?", BRILLIANT: "!!", BLUNDER: "??", INTERESTING: "!?", DUBIOUS: "?!", ONLY: "□"}


def of(marks: Iterable[int]) -> int:
    """The one of a move's NAGs that says how good it is, a bad one first; 0 without any. The others (an evaluation
    of the position, a novelty) are the player's."""
    return min((n for n in marks if n in SYMBOL), key=lambda n: (n not in BAD, n), default=0)


def replaced(marks: Iterable[int], nag: int) -> set[int]:
    """`marks` with `nag` (0: none) as the one that says how good the move is."""
    return ({n for n in marks if n not in SYMBOL} | {nag}) - {0}


HOLDS = 2.0
INACCURACY = 5.0
MISTAKE_FROM = 10.0
BLUNDER_OVER = 20.0
ONLY_GAP = 10.0
RARE = 0.10
TRAP = 0.50
EPS = 1e-9


def loss(best: Eval, move: Eval, mover: chess.Color) -> float:
    return max(0.0, best.win(mover) - move.win(mover))


def bad(best: Eval, move: Eval, mover: chess.Color) -> int:
    """?!, ? or ??, or 0. `move` is the evaluation after the move, from the same search as `best`: its mate count
    includes the move."""
    lost = loss(best, move, mover)
    if lost > BLUNDER_OVER + EPS:
        return BLUNDER
    mate = best.mate_for(mover)
    if mate is not None:
        kept = move.mate_for(mover)
        if kept is None:
            return MISTAKE
        if kept > mate:
            return DUBIOUS
    if lost >= MISTAKE_FROM - EPS:
        return MISTAKE
    if lost >= INACCURACY - EPS:
        return DUBIOUS
    return 0


def holds(best: Eval, move: Eval, mover: chess.Color) -> bool:
    return not bad(best, move, mover) and loss(best, move, mover) <= HOLDS + EPS


def is_only(best: Eval, others: Iterable[Eval], mover: chess.Color) -> bool:
    """`others`: every other legal move's evaluation, or at least the best of them."""
    others = list(others)
    return bool(others) and all(loss(best, o, mover) >= ONLY_GAP - EPS for o in others)


def refined(
    best: Eval,
    move: Eval,
    mover: chess.Color,
    *,
    good: bool,
    only: bool,
    probability: float,
    trap: float,
) -> int:
    """`good`: the move is one of the position's ! moves (it holds, and not every legal move does). `probability`:
    Maia-3's for the move. `trap`: the share of Maia-3's probability on replies that are ? or ??."""
    base = bad(best, move, mover)
    if base:
        return base
    if good and only:
        return BRILLIANT if probability < RARE else ONLY
    if loss(best, move, mover) <= INACCURACY + EPS and trap > TRAP:
        return INTERESTING
    return GOOD if good else 0
