"""Whether a move does something that has to be answered: a check, a capture, a promotion or an attack."""

from __future__ import annotations

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}


def _targets(board: chess.Board, side: chess.Color) -> set[chess.Square]:
    """The pieces (not pawns, not the king) `side` attacks and would win material on: undefended, or worth more than
    the cheapest attacker."""
    out = set()
    for square, piece in board.piece_map().items():
        if piece.color == side or piece.piece_type in (chess.PAWN, chess.KING):
            continue
        attackers = board.attackers(side, square)
        if not attackers:
            continue
        cheapest = min(VALUES[board.piece_type_at(a)] for a in attackers)
        if not board.attackers(not side, square) or VALUES[piece.piece_type] > cheapest:
            out.add(square)
    return out


def is_forcing(board: chess.Board, move: chess.Move) -> bool:
    """`board`: the position before the legal `move`. An attack is a target the mover did not have before."""
    if board.is_capture(move) or move.promotion or board.gives_check(move):
        return True
    after = board.copy(stack=False)
    after.push(move)
    return bool(_targets(after, board.turn) - _targets(board, board.turn))
