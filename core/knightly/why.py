"""The sentences of an explanation (issue #78): a move's line against one other line, in counts a player can check.

Every explanation compares two lines: a move that is not the best one against the best move, and the best move
against the alternative (the move played, or the next best one). `explain.py` builds the two lines; this module
turns what they lead to into fixed sentences, so the same numbers always give the same text.

Material is named in pieces ("a knight down", "wins 2 pawns"), never in points. The other criteria are the counts
of `pillars.py`: checks along the line, legal moves, weak pawns and squares in the opponent's half. A sentence
names at most `MAX_DIFFS` of them, in that order (material first), and only those that differ.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from .pillars import PIECES, Counts

__all__ = ["MAX_DIFFS", "LineFacts", "compare_text", "pieces_text", "tactic_text"]

MAX_DIFFS = 2

_NAMES = {chess.QUEEN: "queen", chess.ROOK: "rook", chess.BISHOP: "bishop", chess.KNIGHT: "knight", chess.PAWN: "pawn"}


@dataclass(frozen=True)
class LineFacts:
    """What a line leads to, from the side that chose its first move: the material balance by piece type (own minus
    the opponent's, once the captures are over), its own counts there, the checks given and received along the
    line, and the forced mate of the line (positive: it mates; negative: it is mated)."""

    balance: dict[int, int]
    counts: Counts
    checks_given: int
    checks_received: int
    mate: int | None = None


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _piece(n: int, piece_type: int) -> str:
    name = _NAMES[piece_type]
    return f"a {name}" if n == 1 else f"{n} {name}s"


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def pieces_text(by_type: dict[int, int]) -> str:
    """Some pieces, most valuable first: {knight: 1, pawn: 2} → "a knight and 2 pawns". Empty for none."""
    items = [_piece(by_type[pt], pt) for pt in PIECES if by_type.get(pt, 0) > 0]
    return _and(items) if items else ""


def tactic_text(san: str, won: dict[int, int], lost: dict[int, int], mate: int | None = None) -> str:
    """The sentence of a tactical line. `won`/`lost`: the pieces the mover takes and gives up once the captures are
    over (counted from before its move). `mate`: the line's forced mate from the mover's side."""
    if mate is not None:
        if mate > 0:
            return f"A tactic decides it: {san} mates in {mate}."
        return f"A tactic decides it: after {san} you are mated in {-mate}."
    parts = []
    if lost_text := pieces_text(lost):
        parts.append(f"loses {lost_text}")
    if won_text := pieces_text(won):
        parts.append(f"wins {won_text}")
    if not parts:
        return ""
    return f"A tactic decides it: after the exchanges {san} {' and '.join(parts)}."


def _material(subject: str, a: LineFacts, b: LineFacts) -> str:
    diff = {pt: a.balance.get(pt, 0) - b.balance.get(pt, 0) for pt in PIECES}
    down = pieces_text({pt: -d for pt, d in diff.items() if d < 0})
    up = pieces_text({pt: d for pt, d in diff.items() if d > 0})
    parts = [f"{down} down"] * bool(down) + [f"{up} up"] * bool(up)
    return f"{subject} ends {' and '.join(parts)}" if parts else ""


def compare_text(subject: str, other: str, a: LineFacts, b: LineFacts) -> str:
    """The sentence comparing the line of `subject` (facts `a`) with the line of `other` (facts `b`), both SAN and
    both from the same side. Empty when none of the counts differ."""
    diffs: list[str] = []
    if b.mate is not None and b.mate > 0 and not (a.mate is not None and a.mate > 0):
        diffs.append(f"{other} mates in {b.mate}")
    if m := _material(subject, a, b):
        diffs.append(m)
    if a.checks_received != b.checks_received:
        diffs.append(
            f"you face {_plural(a.checks_received, 'check')} after {subject}, {b.checks_received} after {other}"
        )
    elif a.checks_given != b.checks_given:
        diffs.append(f"you give {_plural(a.checks_given, 'check')} after {subject}, {b.checks_given} after {other}")
    if a.counts.mobility != b.counts.mobility:
        diffs.append(
            f"you have {_plural(a.counts.mobility, 'legal move')} after {subject}, {b.counts.mobility} after {other}"
        )
    if a.counts.weak_pawns != b.counts.weak_pawns:
        diffs.append(
            f"you have {_plural(a.counts.weak_pawns, 'weak pawn')} after {subject}, {b.counts.weak_pawns} after {other}"
        )
    if a.counts.space != b.counts.space:
        diffs.append(
            f"you control {_plural(a.counts.space, 'square')} in the opponent's half after {subject}, "
            f"{b.counts.space} after {other}"
        )
    if not diffs:
        return ""
    return f"Compared with {other}: " + "; ".join(diffs[:MAX_DIFFS]) + "."
