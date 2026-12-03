"""Which games are annotated completely: a game gives its puzzle candidates once every position of it is.

A game counts once even when a copy of it is stored (the same moves, from another account or a PGN file).
"""

from __future__ import annotations

import chess

from .cache import fen_key
from .model import Game
from .stages.annotate import annotated

# The side codes of the annotations (`stages/annotate`): 1 your moves, 0 your opponents'.
MINE, OPPONENTS = 1, 0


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
