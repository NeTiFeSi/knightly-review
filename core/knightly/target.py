"""How many moves a play-out card asks for (#87, open question 4, decided 2026-12-08).

Stockfish's main line from the puzzle position is walked until it settles: two plies in a row with no capture, check
or promotion, over which the user's win% moves less than `SETTLE` points (the tactics are over, the gain is cashed
in). The card's target is the user's moves up to there plus `EXTRA` (to show the advantage is held), kept between
`LOW` and `HIGH`. A line that ends on the user's move (a mate, or a draw it asked for) settles there; one still unsettled after `HIGH - EXTRA` user
moves gets `HIGH`. A line too short to settle (or one where the user is mated) gives no target: the card then plays its
`playOutMoves`. The line is the best correct answer's: another correct answer plays out as long.

Measured on the 134 roots of #91: the line settles after 1 user move in about half of them (positional puzzles: no
tactics to cash in), after 2–3 in a third, and after 4–8 in the rest (long combinations, attacks on the king).
"""

from __future__ import annotations

import logging
import re

import chess
import chess.engine

from .http import Cancelled
from .model import CardSpec, Choice, NoWdl
from .select import ACCEPTED

log = logging.getLogger(__name__)

QUIET = 2  # plies in a row with no capture, check or promotion
SETTLE = 3.0  # win% points the user's score may move over them
EXTRA = 2  # user moves added after the line settles
LOW, HIGH = 3, 10
DEPTH = 10  # the quick search of each position of the line (as measured for the decision)


def _best_answer(board: chess.Board, card: CardSpec) -> Choice | None:
    """The card's best correct answer (by its score, for the side to move)."""
    white = board.turn == chess.WHITE
    answers = [c for c in (card.played, *card.alternatives) if c.nag in ACCEPTED and c.score.wdl is not None]
    return max(answers, key=lambda c: c.score.win_pct(white), default=None)


def settles(board: chess.Board, pv: list[str], look) -> int | None:
    """The user's moves (the user is to move at `board`, ply 0) made before the line `pv` settles, or None if it
    doesn't. `look(board)`: (the user's win% there, 0..100; the best line from there, UCI). The line goes on with
    `look`'s line when `pv` runs out. `board` keeps the game's moves, for the repetition rule."""
    b = board.copy()
    ahead = list(pv)
    quiet: list[bool] = []
    scores: list[float] = []
    longest = 2 * (HIGH - EXTRA)  # plies past which the target is HIGH anyway
    for i in range(longest + 1):
        if i == longest:
            return HIGH - EXTRA  # still unsettled: a long combination, the longest play-out
        if not ahead:
            return None  # no line to follow
        move = chess.Move.from_uci(ahead.pop(0))
        if move not in b.legal_moves:
            return None
        quiet.append(not (b.is_capture(move) or b.gives_check(move) or move.promotion))
        b.push(move)
        if b.is_game_over() or b.is_repetition(3) or b.is_fifty_moves():  # over, or a draw a player would claim
            # the game ends: the user's mate, or a draw, settles it (their moves to it); the user mated, nothing
            return None if b.is_checkmate() and i % 2 == 1 else i // 2 + 1
        win, line = look(b)
        scores.append(win)
        if not ahead:
            ahead = list(line)
        if i >= 2 and quiet[i] and quiet[i - 1] and abs(scores[i] - scores[i - 2]) < SETTLE:
            return i // 2  # the user's moves before the quiet stretch (plies i-1, i) began
    return None


COMMENT = re.compile(r"\{[^}]*\}")
KR = re.compile(r"\[%kr\s+(\d+)\s*\]")
KRT = re.compile(r"\[%krt\s+(\d+)\s*\]")


def written(pgn: str) -> dict[int, int]:
    """The targets a note's PGN holds, by card number: a comment with `[%kr N]` and `[%krt M]` (0: the card was
    given none)."""
    out = {}
    for c in COMMENT.findall(pgn or ""):
        n, m = KR.search(c), KRT.search(c)
        if n and m:
            out[int(n.group(1))] = int(m.group(1))
    return out


def of(board: chess.Board, card: CardSpec, analyser) -> int | None:
    """The play-out target of the card at `board`: 0 when it has none (written as `[%krt 0]`, so a rebuild doesn't
    search again; the card's setting decides), None when the search failed (nothing written: tried again whenever the note is rebuilt). The positions of the line
    get a quick search each (`analyser.quick`, depth `DEPTH`): the target needs a trend, not a verdict."""
    best = _best_answer(board, card)
    if best is None:
        return 0
    # the answer's own line; one that starts elsewhere is no line of it (the quick search's goes on from the move)
    pv = list(best.pv) if best.pv and best.pv[0] == best.move else [best.move]
    me = board.turn == chess.WHITE

    def look(b: chess.Board) -> tuple[float, list[str]]:
        line = analyser.quick(b, DEPTH).lines[0]
        return line.score.win_pct(me), line.moves

    try:
        n = settles(board, pv, look)
    except (Cancelled, chess.engine.EngineTerminatedError):
        raise  # a stopped update, a dead engine: as for any other search
    except (NoWdl, IndexError, ValueError, chess.engine.EngineError, TimeoutError):
        # no WDL, no line, a move that doesn't parse, a search that failed: the target is optional
        log.warning("no play-out target for %s", board.fen(), exc_info=True)
        return None
    return 0 if n is None else min(HIGH, max(LOW, n + EXTRA))
