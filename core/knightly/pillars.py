"""Five counts that describe a position, each one a player can check on the board: material, king safety,
mobility, space and pawn structure.

The idea of judging a position by a few criteria comes from Levy Rozman (GothamChess, "How To Evaluate ANY Chess
Position", 2021-03-02), whose four criteria are material, king's safety, activity of the pieces, and "space
advantage or pawn structure". This module is our adaptation: space and pawn structure are separate, activity is
mobility, and each criterion is a plain count so the explanation can say exactly what changed:

- material: the pieces of each type on each side;
- king safety: the checks each side gives along a line (`checks`, a property of the line, not of a position);
- mobility: the legal moves the side has;
- space: the squares its pieces (not the king) attack in the opponent's half;
- pawn structure: its weak pawns (doubled or isolated).

The tactic rule (the video's "wild card"): a line is tactical when it ends in mate, or when its material after the
captures differs from the static material by at least a minor piece. A tactical line is told by the tactic.

Pure functions of a `chess.Board`, python-chess only, no engine. `VERSION` is bumped when a count changes.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from . import material

__all__ = ["MINOR", "PIECES", "VERSION", "Counts", "checks", "counts", "is_tactical"]

VERSION = 2  # bump when a count changes

MINOR = material.VALUES[chess.KNIGHT]  # a tactic counts when the material moves by at least this many points
PIECES = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN)  # most valuable first


@dataclass(frozen=True)
class Counts:
    """The counts of one side in one position."""

    pieces: dict[int, int]  # piece type → how many this side has
    mobility: int
    space: int
    weak_pawns: int


def _half(color: chess.Color) -> chess.SquareSet:
    """The opponent's half of the board, from `color`'s side (ranks 5 to 8 for White)."""
    ranks = range(4, 8) if color == chess.WHITE else range(4)
    return chess.SquareSet(sum(chess.BB_RANKS[r] for r in ranks))


def _mobility(board: chess.Board, color: chess.Color) -> int:
    """How many legal moves `color` has (as if it were its turn)."""
    if board.turn == color:
        return board.legal_moves.count()
    b = board.copy(stack=False)
    b.turn = color
    b.ep_square = None
    return b.legal_moves.count()


def _space(board: chess.Board, color: chess.Color) -> int:
    """How many squares of the opponent's half `color`'s pieces (not its king) attack."""
    half = _half(color)
    seen = chess.SquareSet()
    for sq in chess.SquareSet(board.occupied_co[color] & ~board.kings):
        seen |= board.attacks(sq) & half
    return len(seen)


def _weak_pawns(board: chess.Board, color: chess.Color) -> int:
    """How many of `color`'s pawns are doubled (another pawn of its own on the file) or isolated (none on the files
    next to it). A pawn that is both counts once."""
    pawns = board.pieces(chess.PAWN, color)
    files = [len(pawns & chess.SquareSet(chess.BB_FILES[f])) for f in range(8)]
    weak = 0
    for sq in pawns:
        f = chess.square_file(sq)
        isolated = all(files[g] == 0 for g in (f - 1, f + 1) if 0 <= g <= 7)
        weak += files[f] > 1 or isolated
    return weak


def counts(board: chess.Board, color: chess.Color) -> Counts:
    """The counts of `color` in `board`."""
    return Counts(
        pieces={pt: len(board.pieces(pt, color)) for pt in PIECES},
        mobility=_mobility(board, color),
        space=_space(board, color),
        weak_pawns=_weak_pawns(board, color),
    )


def checks(board: chess.Board, moves: list[chess.Move], color: chess.Color) -> tuple[int, int]:
    """(checks `color` gives, checks it receives) along `moves` played from `board`."""
    b = board.copy(stack=False)
    given = received = 0
    for m in moves:
        mover = b.turn
        b.push(m)
        if b.is_check():
            if mover == color:
                given += 1
            else:
                received += 1
    return given, received


def is_tactical(pv_mates: bool, static_material: int, settled_material: int) -> bool:
    """The tactic rule: the line is tactical when it ends in mate, or when its settled material differs from the
    static material by at least a minor piece."""
    return pv_mates or abs(settled_material - static_material) >= MINOR
