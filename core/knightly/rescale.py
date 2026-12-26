"""Version 0.4 gave the ratings in the comments of Chess.com's games on Lichess's scale, without saying so. `folder` puts
them on Chess.com's in the files that have them, as they are written now."""

from __future__ import annotations

import contextlib
import io
import logging
import os
import re
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import chess
import chess.pgn

from . import explore, http, moveinfo, pgnfiles, ratings, reach, summary

log = logging.getLogger(__name__)

_MOVER = re.compile(r"(\bplayers?\s+rated\s+|\bPlayed\s+by\s+(?:under\s+)?\d+%\s+at\s+)(\d+)")
_OTHER = re.compile(r"(\bof\s+replies\s+at\s+)(\d+)(?=\s+are\s+mistakes)")
_ABOUT = re.compile(r"(\bonly\s+expected\s+from\s+about\s+)(\d+)")
# As it was written: a sentence the player changed is theirs.
_LIKE = re.compile(r"\s+".join(map(re.escape, summary.LIKE.split())) + r"(?:,?\s+(?:you|opponent)\s+like\s+\d+–\d+)+\.")
_ANY = re.compile("|".join(p.pattern for p in (_MOVER, _OTHER, _LIKE)))
POOLS = ("rapid", "blitz", "bullet")


def _nodes(game: chess.pgn.Game) -> Iterator[chess.pgn.ChildNode]:
    left: list[chess.pgn.GameNode] = [game]
    while left:
        node = left.pop()
        left += node.variations
        if isinstance(node, chess.pgn.ChildNode):
            yield node


class _Scale:
    """How the ratings of a game read before and now."""

    def __init__(self, headers: chess.pgn.Headers, source: str):
        own = pgnfiles.own_ratings(headers.get("WhiteElo", ""), headers.get("BlackElo", ""))
        self.source, self.played = source, explore.time_class(headers, source)
        # The site's own time class, which the file does not name, may have been another.
        pools = dict.fromkeys((ratings.pool(source, self.played), *POOLS))
        self.before = {pool: pgnfiles.on_maias_scale(own, source, pool) for pool in pools}
        self.now = own or {c: round(self._here(r, self.played)) for c, r in self.before[next(iter(pools))].items()}

    def _here(self, rating: float, pool: str) -> float:
        return ratings.convert(rating, ratings.LICHESS, self.source, pool)

    def pool(self, rating: int, color: chess.Color) -> str | None:
        """The one by which `rating` is the player's on Lichess's scale. None when it is not: it needs no change."""
        if rating == self.now[color]:
            return None
        return next((pool for pool, before in self.before.items() if before[color] == rating), None)

    def comment(self, comment: str, mover: chess.Color) -> str:
        pools: list[tuple[str, int]] = []

        def player(color: chess.Color) -> Callable[[re.Match[str]], str]:
            def one(m: re.Match[str]) -> str:
                pool = self.pool(int(m[2]), color)
                if pool is None:
                    return m[0]
                if color == mover:
                    pools.append((pool, int(m[2])))
                return f"{m[1]}{self.now[color]}"

            return one

        def about(m: re.Match[str]) -> str:
            return f"{m[1]}{reach.shown(int(m[2]), rated, lambda r: self._here(r, pool))}"

        out = _OTHER.sub(player(not mover), _MOVER.sub(player(mover), comment))
        found = _ABOUT.search(out)
        if pools and found:
            pool, rated = pools[-1]
            out = _ABOUT.sub(about, out)
            info = moveinfo.read(out)
            if info:  # the order of new cards goes by how far above the player it was, on Lichess's scale
                out = moveinfo.put(out, {**info, "gap": int(found[2]) - rated})
        like = _LIKE.search(out)
        if like:
            said, kept = summary.say_like(out, summary.played_like(like[0]), self.source, self.played)
            out = _LIKE.sub(lambda m: said, kept)
        return out


def text(pgn: str, source: str) -> str | None:
    """The file's new text, None when nothing changes in it."""
    if source != ratings.CHESSCOM or not _ANY.search(pgn):
        return None
    game = chess.pgn.read_game(io.StringIO(pgn))
    # Whatever else the player put in the file, such as another game, must not be lost.
    if game is None or game.errors or str(game).split() != pgn.split():
        return None
    scale, changed = _Scale(game.headers, source), False
    for node in _nodes(game):
        if node.comment:
            new = scale.comment(node.comment, not node.turn())
            changed |= new != node.comment
            node.comment = new
    return str(game) + "\n" if changed else None


def folder(
    folder: Path,
    cancel: threading.Event,
    resume: threading.Event | None = None,
    message: Callable[[str], None] = lambda m: None,
) -> tuple[list[Path], bool]:
    """Returns the files that were changed, and whether it is done: not when a file could not be read or written now.
    It can be stopped and done again: what is converted stays as it is."""
    if not folder.is_dir():  # a drive that is not there
        return [], False
    out, done = [], True
    files = [(k, p) for k, p in pgnfiles.existing(folder).items() if k.startswith(ratings.CHESSCOM + "-")]
    for i, (_, path) in enumerate(files):
        while resume is not None and not resume.wait(0.5) and not cancel.is_set():
            pass
        if cancel.is_set():
            raise http.Cancelled()
        if i % 50 == 0:
            message(f"Putting the ratings in your comments on Chess.com's scale: {i} of {len(files)}")
        tmp = path.with_suffix(".pgn.tmp")
        try:
            before = path.stat()
            new = text(path.read_text(encoding="utf-8-sig"), ratings.CHESSCOM)
            if new is None:
                continue
            now = path.stat()
            if (now.st_mtime_ns, now.st_size) != (before.st_mtime_ns, before.st_size):
                done = False
                continue
            tmp.write_text(new, encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            log.exception("could not convert the ratings in %s", path)
            done = False
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)
            continue
        except ValueError:  # it never can be read
            log.exception("could not read %s", path)
            continue
        out.append(path)
    return out, done
