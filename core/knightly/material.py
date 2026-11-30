"""A tiny material-only engine: how much material each move keeps once the captures on the board are over.

Material is counted 1/3/3/5/9. The search is a negamax alpha-beta over the moves that change material: after the
move being valued, each side may capture or promote, or stop (stand pat). A side in check can't stop: it answers
the check with any legal move. Quiet checks are not searched (they would make the search as wide as a full one,
and a sacrifice is judged by what it gives up, not by the attack that may follow). A line ends when no capture
or promotion is left, or when the game ends there (checkmate, stalemate, insufficient material, the fifty-move
rule, a threefold repetition counted from the searched position). Every leaf is scored by the material on the
board, checkmate included.

`move_values` is cached by the analyser (`Analyser.material`) under the position's `fen_key` and `VERSION`.

The score is carried along the line (each move adds what it captures and promotes), never recounted. Moves are
searched most valuable victim first, then by least valuable attacker (MVV-LVA): without that order alpha-beta
cuts almost nothing and middlegame positions take seconds. The result depends only on the position's `fen_key`
(its FEN without the move counters): the game's moves before it are not looked at, and the fifty-move count
starts from zero at the searched position.
"""

from __future__ import annotations

import chess

__all__ = ["VALUES", "VERSION", "evaluate", "exchange", "material", "move_values"]

VERSION = 1  # bump when the values change (cached values of another version are computed again)

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
_VALUE = [0, 1, 3, 3, 5, 9, 0]  # by piece type (index 0 unused; the king is worth nothing)
_INF = 1 << 20


def material(board: chess.Board, color: chess.Color) -> int:
    """Material balance (1/3/3/5/9) from `color`'s side."""
    return sum(v * (len(board.pieces(pt, color)) - len(board.pieces(pt, not color))) for pt, v in VALUES.items())


def _gain(board: chess.Board, move: chess.Move) -> int:
    """The material `move` wins for the side making it: what it captures plus what a promotion adds."""
    g = 1 if board.is_en_passant(move) else _VALUE[board.piece_type_at(move.to_square) or 0]
    if move.promotion:
        g += _VALUE[move.promotion] - 1
    return g


def _ordered(board: chess.Board, moves) -> list[tuple[int, chess.Move]]:
    """`moves` with their gain, most valuable victim (and promotion) first, then least valuable attacker."""
    scored = [(_gain(board, m), m) for m in moves]
    scored.sort(key=lambda gm: (-gm[0], _VALUE[board.piece_type_at(gm[1].from_square)]))
    return scored


def _search(board: chess.Board, score: int, alpha: int, beta: int) -> int:
    """Material for the side to move in `board` (`score` = its material now), within the alpha-beta window."""
    if board.is_insufficient_material() or board.is_fifty_moves() or board.is_repetition(3):
        return score
    if board.is_check():
        moves = list(board.generate_legal_moves())
        if not moves:  # checkmate: scored by material, like any end
            return score
        best = -_INF
    else:
        moves = [m for m in board.generate_legal_moves() if m.promotion or board.is_capture(m)]
        if not moves and not any(board.generate_legal_moves()):  # stalemate
            return score
        best = score  # stand pat
        if best >= beta:
            return best
        alpha = max(alpha, best)
    for g, m in _ordered(board, moves):
        board.push(m)
        v = -_search(board, -(score + g), -beta, -alpha)
        board.pop()
        if v > best:
            best = v
            if v > alpha:
                alpha = v
                if alpha >= beta:
                    break
    return best


def _root(board: chess.Board) -> chess.Board:
    """A copy of `board` without its history (repetitions count from here) and with the fifty-move count at zero:
    what the search sees is only what the `fen_key` holds."""
    b = board.copy(stack=False)
    b.halfmove_clock = 0
    return b


def move_values(board: chess.Board) -> dict[str, int]:
    """Each legal move of `board` (UCI) → the material of the side to move after it, once the captures are over.

    Every move is searched with the full window, so each value is exact (not just a bound).
    """
    b = _root(board)
    score = material(b, b.turn)
    out: dict[str, int] = {}
    for g, m in _ordered(b, list(b.legal_moves)):
        b.push(m)
        out[m.uci()] = -_search(b, -(score + g), -_INF, _INF)
        b.pop()
    return out


def evaluate(board: chess.Board) -> int:
    """Material of `board` for the side to move, once the captures are over (it may also stop at once)."""
    b = _root(board)
    return _search(b, material(b, b.turn), -_INF, _INF)


def exchange(board: chess.Board) -> list[chess.Move]:
    """The moves `evaluate` plays out from `board`: at each turn the capture, promotion or answer to check that
    keeps the searched value, until standing pat keeps it (or the game ends). The material it names (which pieces
    change hands) is the one `evaluate` counts."""
    b = _root(board)
    target = _search(b, material(b, b.turn), -_INF, _INF)
    line: list[chess.Move] = []
    for _ in range(64):  # a capture line is short; the bound only guards against a search that disagrees with itself
        if b.is_check():
            moves = list(b.legal_moves)
        else:
            if material(b, b.turn) == target:
                break  # stopping here keeps the value
            moves = [m for m in b.legal_moves if m.promotion or b.is_capture(m)]
        for _g, m in _ordered(b, moves):
            b.push(m)
            if -_search(b, material(b, b.turn), -_INF, _INF) == target:
                line.append(m)
                target = -target
                break
            b.pop()
        else:
            break  # no move keeps the value (a mate, or the end of the line)
    return line
