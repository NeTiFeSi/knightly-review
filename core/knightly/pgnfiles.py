"""One annotated PGN file per game, in one folder. The files are the source of truth: a file that exists is never
annotated again, so what you change in it stays changed. The card's analysis can be saved to it, and `rescale.py` puts
the ratings of old comments on another scale, once."""

from __future__ import annotations

import contextlib
import io
import logging
import os
import re
import time
from collections.abc import Iterator
from pathlib import Path

import chess
import chess.pgn

from . import moveinfo, ratings
from .model import Game

DEFAULT_RATING = 1500
_KEY = re.compile(r"\[((?:lichess|chesscom|pgn)-[^\[\]]+)\]\.pgn$")

log = logging.getLogger(__name__)


def key(game: Game) -> str:
    return f"{game.source}-{_safe(game.id)}"


def _safe(text: str) -> str:
    return re.sub(r"[^\w .-]+", "_", text).strip(" .") or "unknown"


def key_of(path: Path) -> str | None:
    """The game a file in the folder is for, from its name."""
    m = _KEY.search(path.name)
    return m[1] if m else None


def name(game: Game) -> str:
    date = time.strftime("%Y-%m-%d", time.gmtime(game.end_ts)) if game.end_ts else "undated"
    players = f"{_safe(game.white)[:40]} - {_safe(game.black)[:40]}"
    return f"{date} {players} [{key(game)}].pgn"


def existing(folder: Path) -> dict[str, Path]:
    if not folder.is_dir():
        return {}
    out = {}
    for path in sorted(folder.glob("*.pgn")):
        k = key_of(path)
        if k:
            out[k] = path
    return out


class Mainline(chess.pgn.BaseVisitor):
    """A game's headers and the moves played in it, read without building the tree of `chess.pgn.Game`. The tree is full of
    reference cycles, and Anki collects those only every quarter of an hour: thousands of games read that way fill
    the memory."""

    def __init__(self) -> None:
        self.headers = chess.pgn.Headers({})
        self.moves: list[chess.Move] = []
        self.nags: list[set[int]] = []  # of each move
        self.comments: list[str] = []  # of each move
        self.held: set[int] = set()  # indexes of the mistakes that turned out to hold
        self.added = 0  # how many moves were added after the last one
        self._depth = 0  # variations we are inside of

    def begin_headers(self) -> chess.pgn.Headers:
        return self.headers

    def visit_header(self, tagname: str, tagvalue: str) -> None:
        self.headers[tagname] = tagvalue

    def begin_variation(self) -> None:
        self._depth += 1

    def end_variation(self) -> None:
        self._depth -= 1

    def visit_move(self, board: chess.Board, move: chess.Move) -> None:
        if not self._depth:
            self.moves.append(move)
            self.nags.append(set())
            self.comments.append("")

    def visit_nag(self, nag: int) -> None:
        if not self._depth and self.nags:
            self.nags[-1].add(nag)

    def visit_comment(self, comment: str) -> None:
        if not self._depth and self.moves:
            self.comments[-1] = f"{self.comments[-1]} {comment}".strip()
            if moveinfo.is_held(comment):
                self.held.add(len(self.moves) - 1)

    def visit_result(self, result: str) -> None:
        if self.headers.get("Result", "*") == "*":
            self.headers["Result"] = result

    def handle_error(self, error: Exception) -> None:
        log.warning("a move of a PGN could not be read: %s", error)

    def result(self) -> Mainline:
        n = moveinfo.played(self.comments)
        self.added = len(self.moves) - n
        del self.moves[n:], self.nags[n:], self.comments[n:]
        self.held = {i for i in self.held if i < n}
        return self


def read_mainline(text: str) -> Mainline | None:
    return chess.pgn.read_game(io.StringIO(text), Visitor=Mainline)


def read(path: Path) -> chess.pgn.Game | None:
    return chess.pgn.read_game(io.StringIO(path.read_text(encoding="utf-8-sig")))


def nodes(game: chess.pgn.Game) -> Iterator[chess.pgn.GameNode]:
    """`game` and every move of it and its variations, each line to its end before the next one."""
    left: list[chess.pgn.GameNode] = [game]
    while left:
        node = left.pop()
        yield node
        left.extend(reversed(node.variations))


def played(game: chess.pgn.Game) -> list[chess.pgn.ChildNode]:
    """The moves of the game itself, without those added after its last one (see `moveinfo.played`)."""
    line = list(game.mainline())
    return line[: moveinfo.played([n.comment for n in line])]


def note_end(game: chess.pgn.Game) -> None:
    """Note on the game's last move that it is, for `moveinfo.played`."""
    line = played(game)
    if line:
        line[-1].comment = moveinfo.put_end(line[-1].comment)


Stamp = tuple[Path, int, int]  # a file, with its modification time and size


def stamps(folder: Path) -> dict[str, Stamp]:
    """The files of the annotated games in `folder`, by the game's key, as they are now."""
    out = {}
    for key, path in existing(folder).items():
        with contextlib.suppress(OSError):  # deleted just now
            stat = path.stat()
            out[key] = (path, stat.st_mtime_ns, stat.st_size)
    return out


def date(ts: int) -> str:
    return time.strftime("%Y.%m.%d", time.gmtime(ts)) if ts else "????.??.??"


def of_game(game: Game) -> chess.pgn.Game:
    """The game as PGN, not annotated yet: headers, moves and clocks."""
    pg = chess.pgn.Game()
    h = pg.headers
    h["Event"] = game.event or "?"
    h["Site"] = game.url or "?"
    h["Date"] = date(game.end_ts)
    h["White"] = game.white or "?"
    h["Black"] = game.black or "?"
    h["Result"] = game.result
    if game.white_elo:
        h["WhiteElo"] = game.white_elo
    if game.black_elo:
        h["BlackElo"] = game.black_elo
    if game.clock_start:
        h["TimeControl"] = f"{game.clock_start:g}+{game.clock_increment:g}"
    node: chess.pgn.GameNode = pg
    for ply, uci in enumerate(game.moves):
        node = node.add_variation(chess.Move.from_uci(uci))
        if ply < len(game.clocks):
            node.set_clock(game.clocks[ply])
    return pg


def own_ratings(white: str, black: str) -> dict[chess.Color, int]:
    """Each player's rating where the game was played, the other player's when only that is known. Empty without any."""
    known = [int(r) if r.isdigit() else 0 for r in (white, black)]
    if not any(known):
        return {}
    return {chess.WHITE: known[0] or known[1], chess.BLACK: known[1] or known[0]}


def on_maias_scale(own: dict[chess.Color, int], source: str, time_class: str) -> dict[chess.Color, int]:
    """The ratings of `own_ratings` on Lichess's scale, which is the one Maia-3 learned."""
    if not own:
        return dict.fromkeys(chess.COLORS, DEFAULT_RATING)
    return {color: round(ratings.convert(r, source, ratings.LICHESS, time_class)) for color, r in own.items()}


def maia_ratings(game: Game) -> dict[chess.Color, int]:
    return on_maias_scale(own_ratings(game.white_elo, game.black_elo), game.source, game.time_class)


def write(folder: Path, game: Game, annotated: chess.pgn.Game) -> Path | None:
    """Write the game's file in one step. None when the game has a file already."""
    if key(game) in existing(folder):
        return None
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name(game)
    replace(path, str(annotated) + "\n")
    return path


def replace(path: Path, text: str) -> None:
    """Write the file in one step: it is never there in part."""
    tmp = path.with_suffix(".pgn.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
