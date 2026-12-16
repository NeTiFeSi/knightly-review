"""The run: fetch your games, then annotate them one by one, newest to oldest, each into its own PGN file.

A game that has a file is done, so a run that is stopped goes on where it left off the next time.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import chess.engine

from . import http, pgnfiles, sources
from .engine import hash as hash_size
from .engine.discover import popen_kwargs
from .engine.maia import OnnxMaia
from .engine.search import Searcher
from .model import Game
from .options import Options
from .sources import chesscom, lichess, pgn
from .tree import Annotator

log = logging.getLogger(__name__)

Message = Callable[[str], None]
SITE_NAMES = {"lichess": "Lichess", "chesscom": "Chess.com"}


@dataclass
class Result:
    new_games: int = 0
    written: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def fetch(opts: Options, cache, res: Result, cancel: threading.Event, message: Message, force: bool) -> None:
    """Download the accounts' new games and read the PGN inputs that changed. A source failing is a warning."""
    for a in opts.accounts:
        if a.source not in sources.MIN_INTERVAL:
            continue
        mod = lichess if a.source == "lichess" else chesscom
        backfill = mod.needs_backfill(cache, a.name, opts.history_days, opts.time_classes, opts.rated_only)
        if not (sources.due(cache, a.source, a.name) or (force and a.source == "lichess") or backfill):
            continue
        message(f"Fetching {a.name}'s games from {SITE_NAMES[a.source]}…")
        kwargs: dict[str, Any] = {
            "history_days": opts.history_days,
            "time_classes": opts.time_classes,
            "rated_only": opts.rated_only,
            "cancel": cancel,
            "progress": message,
        }
        try:
            if a.source == "lichess":
                res.new_games += lichess.fetch(cache, a.name, token=opts.lichess_token, **kwargs)
            else:
                session = http.session(contact=opts.contact_email)
                res.new_games += chesscom.fetch(cache, a.name, session=session, **kwargs)
            sources.mark_fetched(cache, a.source, a.name)
        except http.Cancelled:
            raise
        except Exception as e:
            log.exception("fetching %s's games from %s failed", a.name, a.source)
            res.warnings.append(f"{SITE_NAMES[a.source]} ({a.name}): {e}")
    if opts.pgn_paths:
        folder = str(Path(opts.pgn_dir).expanduser())
        try:
            res.new_games += pgn.fetch(cache, opts.pgn_paths, cancel=cancel, progress=message, skip=folder)
        except http.Cancelled:
            raise
        except Exception as e:
            log.exception("reading the PGN inputs failed")
            res.warnings.append(f"PGN files: {e}")


def side(game: Game, opts: Options) -> bool | None:
    """Whether you had White in `game`; None when it is not a game of yours."""
    for a in opts.accounts:
        if game.source != "pgn" and a.source != game.source:
            continue
        name = a.name.lower()
        if game.white.lower() == name:
            return True
        if game.black.lower() == name:
            return False
    return None


def my_games(opts: Options, cache) -> list[Game]:
    """Your stored games within the look-back and the filters, newest first."""
    since = sources.since_ts(opts.history_days)
    stored: list[Game] = []
    for a in opts.accounts:
        if a.source in sources.MIN_INTERVAL:
            stored += cache.games(a.source, a.name, since)
    if opts.accounts:
        stored += cache.games_from("pgn", since)
    found: dict[str, Game] = {}
    for g in stored:
        if g.source != "pgn":
            if opts.time_classes and g.time_class not in opts.time_classes:
                continue
            if opts.rated_only and not g.rated:
                continue
        white = side(g, opts)
        if white is not None:
            found.setdefault(g.key, dataclasses.replace(g, user_is_white=white))
    return sorted(found.values(), key=lambda g: g.end_ts, reverse=True)


def annotate_one(
    game: Game,
    opts: Options,
    engine: Any,
    maia: Any,
    cancel: threading.Event,
    resume: threading.Event | None = None,
) -> Any:
    pg = pgnfiles.of_game(game)
    Annotator(Searcher(engine, opts.depth, cancel, resume), maia, pgnfiles.maia_ratings(game)).annotate(
        pg, mine=game.user_is_white
    )
    return pg


def open_engine(opts: Options):
    engine = chess.engine.SimpleEngine.popen_uci(opts.stockfish_path, **popen_kwargs())
    wanted = {"Threads": opts.engine_threads(), "Hash": opts.hash_mb or hash_size.START_MB}
    engine.configure({k: v for k, v in wanted.items() if k in engine.options})
    return engine


def with_hash(
    opts: Options, cache, cancel: threading.Event | None = None, message: Message = lambda m: None
) -> Options:
    """`opts` with the hash size filled in: the one set, or the one measured for this Stockfish, threads and depth
    (measured now if it never was)."""
    if opts.hash_mb:
        return opts
    key = f"hash2:{opts.stockfish_path}:{opts.engine_threads()}:{opts.depth}"
    size = cache.get(key)
    if not size:
        message("Finding the best hash size for Stockfish on this computer…")
        engine = open_engine(opts)
        try:

            def measured(mb: int) -> int:
                engine.configure({"Hash": mb})
                return hash_size.measure(engine, opts.depth, cancel)

            size = hash_size.find(measured)
        finally:
            engine.close()
        cache.set(key, size)
        message(f"Stockfish: {opts.engine_threads()} threads, {size} MB of hash.")
    return dataclasses.replace(opts, hash_mb=int(size))


def open_maia(opts: Options):
    return OnnxMaia(opts.maia_model, str(Path(opts.maia_model).parent / "lib"))


def run(
    opts: Options,
    cache,
    *,
    cancel: threading.Event | None = None,
    message: Message = lambda m: None,
    on_file: Callable[[Path], None] = lambda p: None,
    force: bool = False,
    limit: int = 0,
    resume: threading.Event | None = None,
) -> Result:
    """While `resume` is given and not set, the annotation waits. `on_file` is called with each file as it is written. `limit`: at most so many games (0 = all). Raises
    `http.Cancelled` when `cancel` is set."""
    cancel = cancel or threading.Event()
    res = Result()
    fetch(opts, cache, res, cancel, message, force)
    folder = Path(opts.pgn_dir).expanduser()
    done = pgnfiles.existing(folder)
    todo = [g for g in my_games(opts, cache) if pgnfiles.key(g) not in done]
    if limit:
        todo = todo[:limit]
    if not todo:
        return res
    if not opts.stockfish_path:
        raise RuntimeError("Stockfish is not set up")
    if not opts.maia_model:
        raise RuntimeError("Maia-3 is not set up")
    while resume is not None and not resume.wait(0.2):
        if cancel.is_set():
            raise http.Cancelled()
    opts = with_hash(opts, cache, cancel, message)
    maia = open_maia(opts)
    for i, game in enumerate(todo, start=1):
        if cancel.is_set():
            raise http.Cancelled()
        message(f"Annotating game {i} of {len(todo)}: {game.white} – {game.black}")
        try:
            with ExitStack() as stack:  # a new engine per game: one that died is not used for the next
                engine = open_engine(opts)
                stack.callback(engine.close)
                annotated = annotate_one(game, opts, engine, maia, cancel, resume)
            path = pgnfiles.write(folder, game, annotated)
        except http.Cancelled:
            raise
        except Exception as e:
            log.exception("annotating %s failed", game.key)
            res.warnings.append(f"{game.white} – {game.black}: {e}")
            continue
        if path:
            res.written.append(path)
            on_file(path)
    return res
