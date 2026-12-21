"""Your games as an opening explorer: which of them reached a position, what was played there and how it went."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Iterable, KeysView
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


FileStamp = tuple[Path, int, int]  # with its modification time and size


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
        self.games: list[Entry | None] = []  # None: removed
        self.files: dict[str, FileStamp] = {}  # the PGN files read into it, as they were then
        self._numbers: dict[str, int] = {}  # by the game's key
        self._at: dict[int, list[tuple[int, chess.Move | None]]] = {}  # by the hash of the EPD, to save memory

    def __contains__(self, key: str) -> bool:
        return key in self._numbers

    def keys(self) -> KeysView[str]:
        return self._numbers.keys()

    def add(self, key: str, entry: Entry, start: chess.Board, moves: Iterable[chess.Move]) -> None:
        if key in self:
            return
        number = self._numbers[key] = len(self.games)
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

    def remove(self, key: str) -> None:
        self.files.pop(key, None)
        number = self._numbers.pop(key, None)
        if number is not None:
            self.games[number] = None

    def at(self, board: chess.Board) -> dict[str, Any]:
        entries = ((self.games[n], move) for n, move in self._at.get(hash(board.epd()), []))
        found = [(entry, move) for entry, move in entries if entry is not None]
        moves: dict[chess.Move, list[float | None]] = {}
        for entry, move in found:
            if move is not None and board.is_legal(move):
                moves.setdefault(move, []).append(entry.score)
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
        games = sorted((entry for entry, _ in found), key=lambda g: g.date, reverse=True)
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


def files(opts: Options) -> dict[str, FileStamp]:
    """The PGN files of your annotated games, by the game's key."""
    out = {}
    for key, path in pgnfiles.existing(Path(opts.pgn_dir).expanduser()).items():
        with contextlib.suppress(OSError):  # deleted just now
            stat = path.stat()
            out[key] = (path, stat.st_mtime_ns, stat.st_size)
    return out


def update(index: Index, opts: Options, cache_path: Path | None) -> None:
    """Bring `index` up to date with the files and the downloaded games. Only the files that are new or changed are
    read: building it all takes long."""
    names = {a.name.lower() for a in opts.accounts}
    now = files(opts)
    for key in index.files.keys() - now.keys():
        index.remove(key)
    for key, stamp in now.items():
        if index.files.get(key) == stamp:
            continue
        index.remove(key)  # also a downloaded game that has a file now
        path = stamp[0]
        try:
            game = pgnfiles.read_mainline(path.read_text(encoding="utf-8-sig"))
            start = game.headers.board() if game else None  # raises for a bad FEN or an unknown variant
        except (OSError, UnicodeDecodeError, ValueError):
            log.exception("could not read %s", path)
            continue
        if game is None:
            continue
        h = game.headers
        white, black = h.get("White", "?"), h.get("Black", "?")
        mine = white.lower() in names or black.lower() not in names
        entry = Entry(white, black, h.get("Date", ""), _score(h.get("Result", "*"), mine))
        index.add(key, entry, start, game.moves)
        index.files[key] = stamp
    downloaded = {}
    if cache_path is not None and cache_path.exists():
        cache = SqliteCache(cache_path)
        try:
            downloaded = {pgnfiles.key(g): g for g in walk.my_games(opts, cache)}
        finally:
            cache.close()
    for key in index.keys() - index.files.keys() - downloaded.keys():  # older than the look-back by now
        index.remove(key)
    for key, g in downloaded.items():
        if key in index:
            continue
        entry = Entry(g.white, g.black, pgnfiles.date(g.end_ts), _score(g.result, g.user_is_white))
        index.add(key, entry, chess.Board(), (chess.Move.from_uci(m) for m in g.moves))
