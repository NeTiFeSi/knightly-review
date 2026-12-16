"""How much hash the annotation's Stockfish gets: measured, so that a search leaves about 30 % of it free.

Stockfish plays against itself at the annotation's depth and threads, searching every legal move of each position and
keeping its hash from one move to the next, and says after each search how full the hash got. Usage falls as the hash
grows, so the size is scaled towards the target and the game is played again.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

import chess
import chess.engine

from ..http import Cancelled

log = logging.getLogger(__name__)

TARGET = 700  # permille in use
ACCEPT = (550, 750)
START_MB, MAX_MB = 16, 4096
ROUNDS = 8

PLIES = 24  # of the self-play game


def measure(engine: Any, depth: int, cancel: threading.Event | None = None) -> int:
    """How full the hash gets over a game Stockfish plays against itself, in permille: the 90th percentile of its
    searches, so that one odd position does not set the size."""
    board = chess.Board()
    game = object()  # a new one makes python-chess send ucinewgame: each measurement starts with an empty hash
    used: list[int] = []
    while len(used) < PLIES and not board.is_game_over():
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        limit = chess.engine.Limit(depth=depth)
        infos = engine.analyse(board, limit, multipv=board.legal_moves.count(), game=game)
        used.append(max(i.get("hashfull", 0) for i in infos))
        best = next((i["pv"][0] for i in infos if i.get("pv")), None)
        if best is None:
            break
        board.push(best)
    log.info("hashfull by move (%%): %s", " ".join(str(u // 10) for u in used))
    return sorted(used)[len(used) * 9 // 10] if used else 0


def find(measured: Callable[[int], int]) -> int:
    """The hash size in MB at which `measured(mb)` (permille in use) is closest to the target."""
    size = START_MB
    tried: dict[int, int] = {}
    for _ in range(ROUNDS):
        used = tried[size] = measured(size)
        log.info("hash %d MB: %.0f%% in use", size, used / 10)
        if ACCEPT[0] <= used <= ACCEPT[1]:
            return size
        # A nearly full hash says only that it is too small.
        wanted = size * 4 if used >= 950 else round(size * used / TARGET)
        wanted = max(1, min(MAX_MB, wanted))
        if wanted in tried:
            break
        size = wanted
    return min(tried, key=lambda mb: (abs(tried[mb] - TARGET), mb))
