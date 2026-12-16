"""The comment of an annotated move: fixed sentences filled with the tree's numbers."""

from __future__ import annotations

import chess

from . import nags
from .engine.search import Position
from .winpct import Eval


def _pct(x: float) -> str:
    return f"{x:.0f}%"


def of_move(
    board: chess.Board,
    pos: Position,
    after: Eval,
    nag: int,
    *,
    probability: float,
    trap: float,
    rating: int,
    opponent_rating: int,
) -> str:
    """`board`: the position before the move. `pos`: its search. `after`: the move's evaluation."""
    mover = board.turn
    best, now = pos.best.win(mover), after.win(mover)
    lost = nags.loss(pos.best, after, mover)
    best_san = board.san(pos.best_move)
    mate, kept = pos.best.mate_for(mover), after.mate_for(mover)
    if nag in nags.BAD and mate is not None:
        if kept is None:
            return f"Misses mate in {mate} ({best_san}). Expected score {_pct(best)} → {_pct(now)}."
        if kept > mate:
            return f"Mates in {kept}; {best_san} mates in {mate}."
    if nag in nags.BAD:
        return f"Loses {_pct(lost)} ({_pct(best)} → {_pct(now)}). Best was {best_san} ({_pct(best)})."
    if nag == nags.BRILLIANT:
        found = f"Played by {probability:.0%} of players rated {rating}."
        return f"The only move. {found}" if pos.only else found
    if nag == nags.ONLY:
        return "The only move: every other loses 10% or more."
    if nag == nags.INTERESTING:
        cost = f"Loses {_pct(lost)}" if round(lost) else "Costs nothing"
        return f"{cost}, and {trap:.0%} of replies at {opponent_rating} are mistakes."
    return ""


def of_reply(probability: float, rating: int) -> str:
    share = "under 1%" if probability < 0.01 else f"{probability:.0%}"
    return f"Played by {share} at {rating}."
