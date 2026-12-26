"""What the summary of a game and the statistics both read off its moves."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence

import chess
import chess.pgn

from .winpct import Eval


def accuracy(losses: Sequence[float]) -> int | None:
    """Lichess's accuracy of a move from the expected score it lost, averaged as the mean of the arithmetic and the
    harmonic mean, so that one blunder counts."""
    if not losses:
        return None
    each = [min(100.0, max(1.0, 103.1668 * math.exp(-0.04354 * x) - 3.1669)) for x in losses]
    return round((statistics.fmean(each) + statistics.harmonic_mean(each)) / 2)


def phase(node: chess.pgn.ChildNode, book: int, board: chess.Board | None = None) -> str:
    """`board`: the position the move was played in, when it is known: finding it replays the game."""
    if node.ply() <= max(book, 16):
        return "opening"
    board = board or node.parent.board()
    pieces = chess.popcount(board.occupied & ~board.pawns & ~board.kings)
    return "endgame" if pieces <= 6 else "middlegame"


def white_win(node: chess.pgn.ChildNode) -> float | None:
    """White's expected score after the move, None when it is not evaluated."""
    score = node.eval()
    if score is None:
        board = node.board()
        if board.is_checkmate():
            return 0.0 if board.turn else 100.0
        return 50.0 if board.is_game_over() else None
    return Eval.of(score).win(chess.WHITE)
