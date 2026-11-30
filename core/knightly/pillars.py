"""Five criteria for reading a position, from the side to move: material, king safety, activity, space and pawn structure.

The four criteria of Levy Rozman (GothamChess, "How To Evaluate ANY Chess Position", 2021-03-02) are material,
king's safety, activity of the pieces, and "space advantage or pawn structure". This module is our adaptation of
that method to Stockfish lines: space and pawn structure are separate criteria here, so there are five. The video
does not describe these formulas; they are ours.

Every criterion is a difference, own minus the opponent's, so a positive number favours the side to move. A
A criterion with no king on the board is `None`, not zero: a zero would say the sides are level.

The tactic rule (the video's "wild card"): a line is tactical when its principal variation ends in mate, or when
its material after the captures differs from the static material by at least a minor piece. A tactical line is
judged by the tactic, not by the criteria.

Pure functions of a `chess.Board`, python-chess only, no engine. `VERSION` is bumped when a formula changes.
"""

from __future__ import annotations

import chess

from knightly import material

__all__ = ["CRITERIA", "MINOR", "VERSION", "Profile", "is_tactical", "profile"]

VERSION = 1  # bump when a formula changes (cached profiles of another version are computed again)

CRITERIA = ("material", "king_safety", "activity", "space", "pawns")
MINOR = material.VALUES[chess.KNIGHT]  # a tactic counts when the material moves by at least this many points

Profile = dict[str, float | None]

_PIECES = (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)


def _rank_forward(color: chess.Color, rank: int) -> int:
    """Ranks from `color`'s side: 0 is its back rank, 7 is the opponent's back rank."""
    return rank if color == chess.WHITE else 7 - rank


def _zone(square: chess.Square) -> chess.SquareSet:
    """The king's square and the squares around it."""
    return chess.SquareSet(chess.BB_KING_ATTACKS[square] | chess.BB_SQUARES[square])


def _king_safety_one(board: chess.Board, color: chess.Color) -> float | None:
    """How safe `color`'s king is: pawn shield minus the enemy attacks on the king's zone. None when there is no
    king."""
    king = board.king(color)
    if king is None:
        return None
    attacks = 0
    for sq in _zone(king):
        attacks += len(board.attackers(not color, sq))
    shield = 0
    pawns = board.pieces(chess.PAWN, color)
    step = 1 if color == chess.WHITE else -1
    kr, kf = chess.square_rank(king), chess.square_file(king)
    front = [chess.square(f, kr + step * d) for d in (1, 2) for f in (kf - 1, kf, kf + 1)
             if 0 <= kr + step * d <= 7 and 0 <= f <= 7]
    for f in (kf - 1, kf, kf + 1):
        if 0 <= f <= 7 and any(sq in pawns for sq in front if chess.square_file(sq) == f):
            shield += 1
    return shield - attacks / 2


def _activity_one(board: chess.Board, color: chess.Color) -> float:
    """Mobility of the minor and major pieces, plus the squares they control in the opponent's half, plus a bishop
    pair. Each square counts once per piece that reaches it."""
    own = chess.SquareSet(board.occupied_co[color])
    mobility = 0
    enemy_half = chess.SquareSet(
        sum(chess.BB_RANKS[r] for r in range(8) if _rank_forward(color, r) >= 4)
    )
    controlled = 0
    for pt in _PIECES:
        for sq in chess.SquareSet(board.pieces_mask(pt, color)):
            reach = board.attacks(sq)
            mobility += len(reach - own)
            controlled += len(reach & enemy_half)
    if len(board.pieces(chess.BISHOP, color)) >= 2:
        mobility += 3
    return mobility * 0.1 + controlled * 0.2


def _space_one(board: chess.Board, color: chess.Color) -> float:
    """Squares `color` attacks in the opponent's half: the video's count of space."""
    enemy_half = chess.SquareSet(
        sum(chess.BB_RANKS[r] for r in range(8) if _rank_forward(color, r) >= 4)
    )
    controlled = set()
    for sq in chess.SquareSet(board.occupied_co[color]):
        if board.piece_type_at(sq) == chess.KING:
            continue
        for target in board.attacks(sq):
            if target in enemy_half:
                controlled.add(target)
    return float(len(controlled))


def _pawns_one(board: chess.Board, color: chess.Color) -> float:
    """Passed pawns (a bonus that grows with the rank) minus doubled and isolated pawns."""
    pawns = board.pieces(chess.PAWN, color)
    enemy = board.pieces(chess.PAWN, not color)
    files = [len(chess.SquareSet(pawns & chess.BB_FILES[f])) for f in range(8)]
    score = 0.0
    for sq in pawns:
        f, r = chess.square_file(sq), chess.square_rank(sq)
        if files[f] > 1:
            score -= 0.5
        if all(files[g] == 0 for g in (f - 1, f + 1) if 0 <= g <= 7):
            score -= 0.5
        ahead = range(r + 1, 8) if color == chess.WHITE else range(0, r)
        blockers = [chess.square(g, a) for g in (f - 1, f, f + 1) if 0 <= g <= 7 for a in ahead]
        if not any(sq2 in enemy for sq2 in blockers):
            score += 0.5 + 0.1 * _rank_forward(color, r)
    return score


def _one(board: chess.Board, color: chess.Color) -> dict[str, float | None]:
    """The positional criteria of one colour, before the difference with the opponent's."""
    return {
        "king_safety": _king_safety_one(board, color),
        "activity": _activity_one(board, color),
        "space": _space_one(board, color),
        "pawns": _pawns_one(board, color),
    }


def profile(board: chess.Board) -> Profile:
    """The five criteria of `board` for the side to move, positive when they favour it. `board` should be settled
    (no capture is left to make): the caller plays out the exchanges first, as `material.evaluate` does."""
    me = board.turn
    own = _one(board, me)
    other = _one(board, not me)
    out: Profile = {"material": float(material.evaluate(board))}
    for key in ("king_safety", "activity", "space", "pawns"):
        a, b = own[key], other[key]
        out[key] = None if a is None or b is None else a - b
    return out


def is_tactical(pv_mates: bool, static_material: int, settled_material: int) -> bool:
    """The tactic rule: the line is tactical when it ends in mate, or when its settled material differs from the
    static material by at least a minor piece."""
    return pv_mates or abs(settled_material - static_material) >= MINOR
