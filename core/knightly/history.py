"""Your games one after the other: which came before a game, when each began and ended, and how."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import chess

from .model import Game

REPERTOIRE_PLIES = 40


@dataclass(frozen=True)
class Seen:
    """A position of an earlier game, and the move played there."""

    end_ts: int
    key: str
    move: str
    score: float


class History:
    """Your other games, as the summaries look at them. Built once for a run."""

    def __init__(self, games: Sequence[Game], folder: Path | None = None):
        real = [g for g in games if g.result != "*"]
        self.games = sorted(real, key=lambda g: g.end_ts)
        self.folder = folder
        self.positions: dict[str, list[Seen]] = {}
        for g in self.games:
            board, here = chess.Board(), set()
            for uci in g.moves[:REPERTOIRE_PLIES]:
                epd = board.epd()
                if epd not in here:
                    here.add(epd)
                    self.positions.setdefault(epd, []).append(Seen(g.end_ts, g.key, uci, g.user_result()))
                try:
                    board.push_uci(uci)
                except ValueError:
                    break

    def before(self, game: Game) -> list[Game]:
        return [g for g in self.games if g.end_ts < game.end_ts and g.key != game.key]

    def seen(self, board: chess.Board, game: Game) -> list[Seen]:
        return [s for s in self.positions.get(board.epd(), []) if s.end_ts < game.end_ts and s.key != game.key]


def started(game: Game) -> int:
    """When the game began, or 0 when nothing says."""
    if game.start_ts:
        return game.start_ts
    if game.clocks and game.clock_start and game.end_ts and game.source != "pgn":
        return int(game.end_ts - sum(spent(game)))
    return 0


def ended(game: Game) -> int:
    """When the game ended, or 0 when nothing says."""
    if game.source == "pgn":  # a PGN says when the game began
        if not game.start_ts:
            return 0
        return int(game.start_ts + sum(spent(game)))
    return game.end_ts


def spent(game: Game) -> list[float]:
    """Seconds spent on each move."""
    out = []
    for ply, left in enumerate(game.clocks):
        had = game.clocks[ply - 2] if ply >= 2 else game.clock_start
        out.append(max(0.0, had - left + (game.clock_increment if ply >= 2 else 0)))
    return out


_HOW = {
    "mate": "checkmate",
    "resign": "resignation",
    "outoftime": "time",
    "timeout": "abandonment",
    "stalemate": "stalemate",
}


def how(game: Game) -> str:
    """How the game ended, as far as known: "resignation", "time", …"""
    text = game.termination.strip()
    if text in _HOW:
        return _HOW[text]
    m = re.search(r"(?:won by|drawn by) (.+)$", text, re.IGNORECASE)
    if m:
        return m[1].rstrip(".").lower()
    if "time forfeit" in text.lower():
        return "time"
    board = chess.Board()
    try:
        for uci in game.moves:
            board.push_uci(uci)
    except ValueError:
        return ""
    if board.is_checkmate():
        return "checkmate"
    return "stalemate" if board.is_stalemate() else ""
