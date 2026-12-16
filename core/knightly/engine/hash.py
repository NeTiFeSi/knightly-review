"""How much hash the annotation's Stockfish gets: measured, so that a search leaves about 30 % of it free.

The measurement searches a few middlegame positions as the annotation does (its depth, its number of lines, the
configured threads) and reads how full Stockfish says the hash got. Usage falls as the hash grows, so the size is
scaled towards the target and measured again.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

import chess
import chess.engine

from ..http import Cancelled
from .search import LINES

log = logging.getLogger(__name__)

TARGET = 700  # permille in use
ACCEPT = (550, 750)
START_MB, MAX_MB = 16, 4096
ROUNDS = 8

POSITIONS = (
    "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
    "r1b2rk1/ppqnbppp/2pp1n2/3Pp3/2P1P3/2NB1N2/PP3PPP/R1BQ1RK1 w - - 1 9",
    "rnbq1rk1/ppp1bppp/4pn2/3p4/2PP4/5NP1/PP2PPBP/RNBQ1RK1 b - - 3 6",
    "r2q1rk1/1b1nbppp/pp1ppn2/8/2PQP3/1PN2NP1/P4PBP/R1BR2K1 w - - 1 12",
    "2rq1rk1/pb1nbppp/1p2pn2/2pp4/3P4/1PNBPN2/PBQ2PPP/2RR2K1 b - - 5 12",
)


def measure(engine: Any, depth: int, cancel: threading.Event | None = None) -> int:
    """How full the hash gets, in permille: the fullest of the searches of `POSITIONS`."""
    fullest = 0
    for fen in POSITIONS:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        # A new `game` makes python-chess send ucinewgame, which empties the hash.
        infos = engine.analyse(chess.Board(fen), chess.engine.Limit(depth=depth), multipv=LINES, game=object())
        fullest = max([fullest, *(i.get("hashfull", 0) for i in infos)])
    return fullest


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
