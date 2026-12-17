"""An engine evaluation, and the expected score it stands for: Lichess's win% formula on centipawns.

https://lichess.org/page/accuracy. Centipawns are clamped to ±1000, as Lichess does; a forced mate is 100 or 0.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import chess
import chess.engine

K = 0.00368208
CP_LIMIT = 1000


@dataclass(frozen=True)
class Eval:
    """From White's side. Exactly one of `cp` and `mate` is set; `mate` counts moves to the mate, and a mate that is
    already on the board is `mate=0` with its `winner`."""

    cp: int | None = None
    mate: int | None = None
    winner: chess.Color | None = None

    @classmethod
    def of(cls, score: chess.engine.PovScore) -> Eval:
        white = score.white()
        if not white.is_mate():
            return cls(cp=white.score())
        n = white.mate()
        assert n is not None
        if n == 0:
            return cls(mate=0, winner=white == chess.engine.MateGiven)
        return cls(mate=n, winner=n > 0)

    def win(self, color: chess.Color) -> float:
        """Expected score of `color`, 0 to 100."""
        if self.mate is not None:
            return 100.0 if self.winner == color else 0.0
        cp = max(-CP_LIMIT, min(CP_LIMIT, self.cp or 0))
        if color == chess.BLACK:
            cp = -cp
        return 100 / (1 + math.exp(-K * cp))

    def mate_for(self, color: chess.Color) -> int | None:
        """Moves in which `color` mates by force (0: it has), or None."""
        if self.mate is None or self.winner != color:
            return None
        return abs(self.mate)

    def pov(self) -> chess.engine.PovScore | None:
        """For a `[%eval]` comment; None for a mate on the board, which needs none."""
        if self.mate == 0:
            return None
        score = chess.engine.Cp(self.cp or 0) if self.mate is None else chess.engine.Mate(self.mate)
        return chess.engine.PovScore(score, chess.WHITE)


DRAW = Eval(cp=0)


def of_game_over(board: chess.Board) -> Eval:
    if board.is_checkmate():
        winner = not board.turn
        return Eval(mate=0, winner=winner)
    return DRAW
