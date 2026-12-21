"""Your games as an opening explorer: which of them reached a position, what was played there and how it went."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chess

from . import pgnfiles, walk
from .cache import SqliteCache
from .options import Options

log = logging.getLogger(__name__)

PLIES = 120  # of each game that are indexed
LISTED = 8  # games named in an answer, newest first


@dataclass(frozen=True)
class Entry:
    white: str
    black: str
    date: str
    score: float | None  # yours: 1, 0.5 or 0; None for a game without a result


def _score(result: str, white: bool) -> float | None:
    points = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}.get(result)
    return points if points is None or white else 1 - points


class Index:
    def __init__(self) -> None:
        self.games: list[Entry] = []
        self._seen: set[str] = set()
        self._at: dict[int, list[tuple[int, chess.Move | None]]] = {}  # by the hash of the EPD, to save memory

    def __contains__(self, key: str) -> bool:
        return key in self._seen

    def add(self, key: str, entry: Entry, start: chess.Board, moves: Iterable[chess.Move]) -> None:
        if key in self._seen:
            return
        self._seen.add(key)
        number = len(self.games)
        self.games.append(entry)
        board, here = start.copy(stack=False), set()
        moves = list(moves)[:PLIES]
        for ply, move in enumerate([*moves, None]):
            position = hash(board.epd())
            if position not in here:  # a game that repeats a position counts once
                here.add(position)
                self._at.setdefault(position, []).append((number, move))
            if move is None or not board.is_legal(move):
                break
            board.push(move)

    def at(self, board: chess.Board) -> dict[str, Any]:
        found = self._at.get(hash(board.epd()), [])
        moves: dict[chess.Move, list[float | None]] = {}
        for number, move in found:
            if move is not None and board.is_legal(move):
                moves.setdefault(move, []).append(self.games[number].score)
        rows = [
            {
                "uci": board.uci(move, chess960=True),
                "san": board.san(move),
                "games": len(scores),
                "win": scores.count(1.0),
                "draw": scores.count(0.5),
                "loss": scores.count(0.0),
            }
            for move, scores in moves.items()
        ]
        rows.sort(key=lambda r: -r["games"])
        games = sorted((self.games[n] for n, _ in found), key=lambda g: g.date, reverse=True)
        return {
            "games": len(found),
            "moves": rows,
            "list": [{"white": g.white, "black": g.black, "date": g.date, "score": g.score} for g in games[:LISTED]],
        }


def build(opts: Options, cache_path: Path | None) -> Index:
    """The index of your annotated games and of the games downloaded for your accounts."""
    index = Index()
    update(index, opts, cache_path)
    return index


def update(index: Index, opts: Options, cache_path: Path | None) -> None:
    """Add to `index` the games it does not have yet. Only those are read: building it all takes long."""
    names = {a.name.lower() for a in opts.accounts}
    for key, path in pgnfiles.existing(Path(opts.pgn_dir).expanduser()).items():
        if key in index:
            continue
        try:
            game = pgnfiles.read_mainline(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, ValueError):
            log.exception("could not read %s", path)
            continue
        if game is None:
            continue
        h = game.headers
        white, black = h.get("White", "?"), h.get("Black", "?")
        mine = white.lower() in names or black.lower() not in names
        entry = Entry(white, black, h.get("Date", ""), _score(h.get("Result", "*"), mine))
        index.add(key, entry, h.board(), game.moves)
    if cache_path is not None and cache_path.exists():
        cache = SqliteCache(cache_path)
        try:
            for g in walk.my_games(opts, cache):
                key = pgnfiles.key(g)
                if key in index:
                    continue
                entry = Entry(g.white, g.black, pgnfiles.date(g.end_ts), _score(g.result, g.user_is_white))
                index.add(key, entry, chess.Board(), (chess.Move.from_uci(m) for m in g.moves))
        finally:
            cache.close()
