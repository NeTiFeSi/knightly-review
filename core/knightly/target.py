"""How many moves a play-out card asks for (#87, open question 4, decided 2026-12-08).

Stockfish's main line from the puzzle position is walked until it settles: two plies in a row with no capture, check
or promotion, over which the user's win% moves less than `SETTLE` points (the tactics are over, the gain is cashed
in). The card's target is the user's moves up to there plus `EXTRA` (to show the advantage is held), kept between
`LOW` and `HIGH`. A line that ends in the user's mate settles there; one still unsettled after `HIGH - EXTRA` user
moves gets `HIGH`. A line too short to settle (or one where the user is mated) gives no target: the card then plays its
`playOutMoves`. The line is the best correct answer's: another correct answer plays out as long.

Measured on the 134 roots of #91: the line settles after 1 user move in about half of them (positional puzzles: no
tactics to cash in), after 2–3 in a third, and after 4–8 in the rest (long combinations, attacks on the king).
"""

from __future__ import annotations

import chess

from .model import CardSpec, Choice, NoWdl
from .select import ACCEPTED

QUIET = 2  # plies in a row with no capture, check or promotion
SETTLE = 3.0  # win% points the user's score may move over them
EXTRA = 2  # user moves added after the line settles
LOW, HIGH = 3, 10


def _best_answer(board: chess.Board, card: CardSpec) -> Choice | None:
    """The card's best correct answer (by its score, for the side to move)."""
    white = board.turn == chess.WHITE
    answers = [c for c in (card.played, *card.alternatives) if c.nag in ACCEPTED and c.score.wdl is not None]
    return max(answers, key=lambda c: c.score.win_pct(white), default=None)


def settles(board: chess.Board, pv: list[str], win_pct) -> int | None:
    """The user's moves (the user is to move at `board`, ply 0) made before the line `pv` settles, or None if it
    doesn't. `win_pct(board)`: the user's win% at a position (0..100)."""
    b = board.copy(stack=False)
    quiet: list[bool] = []
    scores: list[float] = []
    longest = 2 * (HIGH - EXTRA)  # plies past which the target is HIGH anyway
    for i, uci in enumerate(pv):
        if i >= longest:
            return HIGH - EXTRA  # still unsettled: a long combination, the longest play-out
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            return None
        quiet.append(not (b.is_capture(move) or b.gives_check(move) or move.promotion))
        b.push(move)
        if b.is_checkmate():
            return i // 2 + 1 if i % 2 == 0 else None  # the user's mate settles it: their moves to it
        if b.is_game_over():
            return None
        scores.append(win_pct(b))
        if i >= 2 and quiet[i] and quiet[i - 1] and abs(scores[i] - scores[i - 2]) < SETTLE:
            return i // 2  # the user's moves before the quiet stretch (plies i-1, i) began
    return None


def of(board: chess.Board, card: CardSpec, analyser) -> int:
    """The play-out target of the card at `board` (0: none, the card's setting decides)."""
    best = _best_answer(board, card)
    if best is None:
        return 0
    pv = list(best.pv)
    if not pv or pv[0] != best.move:
        pv = [best.move, *pv]
    me = board.turn == chess.WHITE

    def win_pct(b: chess.Board) -> float:
        return analyser.top(b, 1).score.win_pct(me)

    try:
        n = settles(board, pv, win_pct)
    except (NoWdl, LookupError):  # no WDL, no line: the card's own setting
        return 0
    return 0 if n is None else min(HIGH, max(LOW, n + EXTRA))
