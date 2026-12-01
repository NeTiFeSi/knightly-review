"""The base the candidates are judged against: the games of the base (yours, for now), the annotations saved for
them, and the thresholds that come out of them (`thresholds.py`).

A game counts once even when a copy of it is stored (the same moves, from another account or a PGN file). Every
move a game made counts once per game, for both sides, so a line you play in 50 games weighs 50.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from . import stats
from .cache import fen_key
from .config import Config
from .model import Game
from .stages.annotate import annotated, positions, scan_from_json
from .thresholds import MATE, Thresholds, compute

# The side codes of the annotations (`stages/annotate`): 1 your moves, 0 your opponents'.
MINE, OPPONENTS = 1, 0


@dataclass(frozen=True)
class Spread:
    """What the candidates are judged against, and how much of the base is annotated yet."""

    thresholds: Thresholds
    complete: int  # games with every position they need annotated
    games: int  # distinct games in the base
    have: dict  # the annotations saved (`cache.annotations()`), read once


def distinct(games: list[Game]) -> list[Game]:
    """Each sequence of moves once, the first one kept (the games come newest first)."""
    seen: set[tuple[str, ...]] = set()
    out: list[Game] = []
    for g in games:
        key = tuple(g.moves)
        if key not in seen:
            seen.add(key)
            out.append(g)
    return out


def _units(by_ply: dict[int, dict[str, stats.Pos]]):
    """(ply, unit, side code) for every position with a choice, on both sides."""
    for ply in by_ply:
        for mine in (True, False):
            for u in positions(by_ply, ply, mine):
                yield ply, u, int(mine)


def is_complete(game: Game, have: dict) -> bool:
    """Whether every position of `game` with a choice has the line of the move `game` played there, for the side
    to move: what the annotate stage writes for a game (`annotate_game`). Other games' moves at the same positions
    don't count: they are annotated with those games, newest first."""
    board = chess.Board()
    user = chess.WHITE if game.user_is_white else chess.BLACK
    for ply, move in enumerate(game.moves):
        code = MINE if board.turn == user else OPPONENTS
        if board.legal_moves.count() > 1 and not annotated(have.get((fen_key(board.fen()), ply, code)), {move}):
            return False
        board.push_uci(move)
    return True


def complete_games(games: list[Game], have: dict) -> list[Game]:
    """The games of `games` annotated completely (see `is_complete`), in their order."""
    return [g for g in games if is_complete(g, have)]


def samples(by_ply: dict[int, dict[str, stats.Pos]], have: dict, floor: float) -> list[tuple[str, float]]:
    """(group, loss) for every annotated move at or above the floor, once per game that played it, both sides.
    The group is the position's game phase, or MATE for a forced-mate position. Moves under the floor can never be
    a puzzle, so they are not part of the spread."""
    out: list[tuple[str, float]] = []
    for ply, u, code in _units(by_ply):
        row = have.get((u.pos.key, ply, code))
        if not annotated(row, u):
            continue
        u.scan = scan_from_json(row[1])
        losses = u.losses()
        group = MATE if u.is_mate() else u.pos.phase
        for move, st in u.played.items():
            n = st.mine if code == MINE else st.opp
            if move in losses and losses[move] >= floor and n:
                out.extend([(group, losses[move])] * n)
    return out


def assess(cfg: Config, cache, games: list[Game]) -> Spread:
    """The thresholds of the base `games` (newest first) and how many of its games are annotated."""
    base = distinct(games)
    by_ply = stats.collect(base)
    have = cache.annotations()
    select = cfg.select
    thresholds = compute(samples(by_ply, have, select.min_loss), k=select.mad_k, floor=select.min_loss)
    complete = len(complete_games(base, have))
    return Spread(thresholds=thresholds, complete=complete, games=len(base), have=have)


KEY = "spread_thresholds"  # the cache key of the thresholds last judged on (`run_select` writes, the build reads)


def save(cache, thresholds: Thresholds) -> None:
    cache.set(KEY, thresholds.to_json())


def load(cache) -> Thresholds | None:
    d = cache.get(KEY)
    return Thresholds.from_json(d) if d else None
