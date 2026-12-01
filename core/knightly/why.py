"""The explanation of an alternative (issue #38): why the move was accepted or not, from the five criteria of
`pillars.py`, measured on the engine's lines.

Two groups of positions: the accepted ones (the solution trees' positions after the accepted moves) and the
rejected ones (the principal variations of the rejected moves). `measure` says, per criterion, how far the two
groups differ (a standardised difference, the effect), so the criteria that separate them are the ones the text
names. Nothing is calibrated: the ranking by effect is the rule, and there are no thresholds.

Every profile here is seen by the side that chose the move (positive favours it). `chooser_profile` turns the
profile of the position after a move (the opponent to move) into that view.

The text is made of fixed templates, one per criterion and direction, so it is the same for the same numbers.
Tactical lines get the tactic sentence instead of the criteria (`tactic_text`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import chess

from .pillars import CRITERIA, Profile, profile

__all__ = ["Measure", "chooser_profile", "measure", "move_text", "tactic_text"]

NAMES = {
    "material": "material",
    "king_safety": "king safety",
    "activity": "activity",
    "space": "space",
    "pawns": "pawn structure",
}
LOSES = {
    "material": "gives up material",
    "king_safety": "exposes the king",
    "activity": "loses activity",
    "space": "gives up space",
    "pawns": "weakens the pawn structure",
}
KEEPS = {
    "material": "keeps the material",
    "king_safety": "keeps the king safe",
    "activity": "keeps its activity",
    "space": "keeps its space",
    "pawns": "keeps the pawn structure sound",
}


@dataclass
class Measure:
    """Per criterion: the mean in each group, and the difference between them in units of the criterion's spread
    (`effect`, accepted minus rejected). None when a group has too few positions, or when the criterion does not vary."""

    accepted: Profile
    rejected: Profile
    effect: Profile


def chooser_profile(after: chess.Board) -> Profile:
    """The profile of the position after a move, from the view of the side that made the move."""
    return {k: (None if v is None else -v) for k, v in profile(after).items()}


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _sd(xs: list[float], mean: float) -> float:
    return math.sqrt(sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)) if len(xs) > 1 else 0.0


def measure(accepted: list[Profile], rejected: list[Profile]) -> Measure:
    """How the two groups differ on each criterion. The effect is the difference of the means over the standard
    deviation of that criterion across both groups together, so every criterion is on its own spread. A criterion
    with no spread (the same value everywhere) has no effect: it cannot tell the groups apart, and it is left out
    of the ranking. Too few positions in a group also give no effect."""
    means_a: Profile = {}
    means_r: Profile = {}
    effect: Profile = {}
    for c in CRITERIA:
        xa = [p[c] for p in accepted if p.get(c) is not None]
        xr = [p[c] for p in rejected if p.get(c) is not None]
        ma, mr = _mean(xa), _mean(xr)
        means_a[c], means_r[c] = ma, mr
        if ma is None or mr is None or len(xa) < 2 or len(xr) < 2:
            effect[c] = None
            continue
        both = xa + xr
        spread = _sd(both, _mean(both) or 0.0)
        effect[c] = None if spread == 0 else (ma - mr) / spread
    return Measure(accepted=means_a, rejected=means_r, effect=effect)


def _usable(m: Measure, p: Profile) -> list[str]:
    """The criteria this move, this group split and this profile can be compared on."""
    return [
        c
        for c in CRITERIA
        if p.get(c) is not None and m.effect.get(c) and m.accepted[c] is not None and m.rejected[c] is not None
    ]


def _contribution(m: Measure, p: Profile, c: str) -> float:
    """Positive when the move sits on the accepted side of the midpoint between the two groups, negative on the
    rejected side, for criterion `c`."""
    mid = (m.accepted[c] + m.rejected[c]) / 2
    direction = 1 if m.accepted[c] > m.rejected[c] else -1
    return (p[c] - mid) * direction


def move_text(p: Profile, m: Measure, best: Profile | None = None) -> str:
    """The explanation of one move with profile `p`. `best`: the profile of the engine's best move, when this is
    another move. The position sentence names the criterion that separates the groups most; the move sentence
    names the criterion where the move is on the rejected side (or, if none, where it is on the accepted side);
    the best-move sentence names the criterion where the best move is stronger than this one."""
    usable = _usable(m, p)
    if not usable:
        return ""
    top = max(usable, key=lambda c: abs(m.effect[c]))  # type: ignore[arg-type]
    parts = [f"The position turns on {NAMES[top]}."]
    contrib = {c: _contribution(m, p, c) for c in usable}
    lost = [c for c in usable if contrib[c] < 0]
    if lost:
        worst = min(lost, key=lambda c: contrib[c])
        parts.append(f"This move {LOSES[worst]}, which the accepted moves keep.")
    else:
        kept = max(usable, key=lambda c: contrib[c])
        parts.append(f"This move {KEEPS[kept]}, as the accepted moves do.")
    if best is not None:
        behind = [c for c in usable if best.get(c) is not None and _contribution(m, best, c) > contrib[c]]
        if behind:
            c = max(behind, key=lambda c: _contribution(m, best, c) - contrib[c])
            parts.append(f"The best move is stronger on {NAMES[c]}.")
    return " ".join(parts)


def tactic_text(gain: int, mate_in: int | None = None) -> str:
    """The sentence for a tactical line (see `pillars.is_tactical`), from the chooser's view. `gain`: the material
    the chooser wins (positive) or loses (negative) after the exchanges, against the static material. `mate_in`:
    the number of moves to the mate in the line, when it ends in one (then `gain` is not used)."""
    if mate_in is not None:
        return f"A tactic decides it: mate in {mate_in}."
    if gain == 0:
        return ""
    verb = "wins" if gain > 0 else "loses"
    return f"A tactic decides it: after the exchanges it {verb} {abs(gain)} points of material."
