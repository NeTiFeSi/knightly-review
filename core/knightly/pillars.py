"""The tactic rule: when a line is told by its tactic (issue #78).

A line is tactical when it ends in mate, or when its material after the captures differs from the static material by
at least a minor piece. The five counts this module once held (mobility, space, weak pawns…, after GothamChess's
criteria) were dropped in #96: a count that differs is not a reason the reader can trust.

Pure functions, python-chess only, no engine.
"""

from __future__ import annotations

import chess

from . import material

__all__ = ["MINOR", "PIECES", "is_tactical"]

MINOR = material.VALUES[chess.KNIGHT]  # a tactic counts when the material moves by at least this many points
PIECES = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN)  # most valuable first


def is_tactical(pv_mates: bool, static_material: int, settled_material: int) -> bool:
    """The tactic rule: the line is tactical when it ends in mate, or when its settled material differs from the
    static material by at least a minor piece."""
    return pv_mates or abs(settled_material - static_material) >= MINOR
