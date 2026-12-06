"""How well you played one game, from its annotations, and whether that game gets puzzles at all.

Only your moves that say something count:
  - not the first `OPENING_PLIES` plies (book moves, played from memory);
  - not where the best line is a forced mate (a long mate you know how to give, or can't avoid);
  - not where the game is decided already: the best move keeps at least `DECIDED` of the expected score, or at most
    100 - `DECIDED` (a won endgame played out slowly, or the last moves before resigning).
With fewer than `MIN_MOVES` such moves the metrics are unknown (None), and no rule acts on them: a short game lost
to one blunder says nothing about the player.

The metrics:
  - accuracy: Lichess's move accuracy (lichess.org/page/accuracy), `103.1668·e^(−0.04354·loss) − 3.1669`, applied
    to each move's loss of expected score (engine WDL, the loss every stage uses); the game's is the mean of the
    plain and the harmonic mean of its moves' (Lichess also weighs the moves by volatility: left out here);
  - ACPL: the average centipawn loss, each evaluation clamped to ±1000 as Lichess does;
  - Elo: a rough estimate from the ACPL, `3100·e^(−0.01·ACPL)` (an informal fit from the Lichess forum). Measured
    on 300 Chess.com games it does not follow the real rating at all (r ≈ 0.03): with Maia-3 set up, the Elo comes
    from it instead (engine/maia.py, r ≈ 0.34).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import chess

from . import ratings
from .cache import fen_key
from .config import Select
from .model import Game, Score
from .stages.annotate import MINE, annotated, scan_from_json

OPENING_PLIES = 16
DECIDED = 90.0
MIN_MOVES = 10
CP_CAP = 1000
RULES = ("won", "accuracy", "acpl", "elo")  # cheapest first: the Elo may need Maia-3


@dataclass(frozen=True)
class Play:
    """Your play in one game (None: too few moves counted to tell)."""

    moves: int  # the moves counted
    accuracy: float | None
    acpl: float | None

    @property
    def elo(self) -> float | None:
        return None if self.acpl is None else elo_of(self.acpl)


def move_accuracy(loss: float) -> float:
    """Lichess's accuracy of one move that lost `loss` points of expected score (0–100)."""
    return min(100.0, max(0.0, 103.1668 * math.exp(-0.04354 * max(0.0, loss)) - 3.1669))


def elo_of(acpl: float) -> float:
    """A rough Elo from an average centipawn loss (see the module docstring)."""
    return 3100 * math.exp(-0.01 * acpl)


def _cp(score: Score, white: bool) -> int:
    """The evaluation in centipawns from the mover's side, clamped to ±CP_CAP (a mate counts as the cap)."""
    if score.mate is not None:
        cp = CP_CAP if score.mate > 0 else -CP_CAP
    else:
        cp = max(-CP_CAP, min(CP_CAP, score.cp or 0))
    return cp if white else -cp


def _accuracy(moves: list[float]) -> float:
    mean = sum(moves) / len(moves)
    harmonic = len(moves) / sum(1 / max(a, 1e-9) for a in moves) if all(moves) else 0.0
    return (mean + harmonic) / 2


def play(game: Game, have: dict) -> Play:
    """Your play in `game`, from the annotations `have` (`cache.annotations()`)."""
    board = chess.Board()
    user = chess.WHITE if game.user_is_white else chess.BLACK
    accs: list[float] = []
    cps: list[int] = []
    for ply, move in enumerate(game.moves):
        if board.turn == user and ply >= OPENING_PLIES and board.legal_moves.count() > 1:
            row = have.get((fen_key(board.fen()), ply, MINE))
            if annotated(row, {move}):
                best, lines = scan_from_json(row[1])
                white = board.turn == chess.WHITE
                top = best.score.win_pct(white)
                if best.score.mate is None and 100 - DECIDED < top < DECIDED:
                    played = lines[move].score
                    accs.append(move_accuracy(top - played.win_pct(white)))
                    cps.append(max(0, _cp(best.score, white) - _cp(played, white)))
        board.push_uci(move)
    if len(accs) < MIN_MOVES:
        return Play(len(accs), None, None)
    return Play(len(accs), _accuracy(accs), sum(cps) / len(cps))


def skips(
    game: Game,
    have: dict,
    sel: Select,
    elo: Callable[[], float | None] | None = None,
    site: str = ratings.LICHESS,
) -> bool:
    """Whether `game` gets no puzzles, by the rules chosen in `sel` (`skip_rules`, `skip_logic`). A rule whose
    metric is unknown (too few moves counted) does not hold. `elo()`: the Elo of your play in the game from
    another source (Maia-3, engine/maia.py), asked only when the answer depends on it; without it, the estimate
    from the ACPL (`elo_of`). Both are Lichess ratings: they are compared with `skip_elo_above` on `site`'s scale
    (`skip_elo_site`, resolved by the caller), at the game's time control. The rules are checked cheapest first,
    and only until the answer is known."""
    rules = sorted((r for r in sel.skip_rules if r in RULES), key=RULES.index)
    if not rules:
        return False
    play_of: list[Play] = []

    def p() -> Play:
        if not play_of:
            play_of.append(play(game, have))
        return play_of[0]

    def holds(rule: str) -> bool:
        if rule == "won":
            return game.user_result() == 1.0
        if rule == "accuracy":
            return p().accuracy is not None and p().accuracy > sel.skip_accuracy_above
        if rule == "acpl":
            return p().acpl is not None and p().acpl < sel.skip_acpl_below
        estimate = elo() if elo is not None else p().elo
        if estimate is None:
            return False
        return ratings.convert(estimate, ratings.LICHESS, site, game.time_class) > sel.skip_elo_above

    if sel.skip_logic == "all":
        return all(holds(r) for r in rules)
    return any(holds(r) for r in rules)
