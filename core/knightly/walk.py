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

from . import http, pgnfiles, rescale, sources, summary
from .engine.discover import popen_kwargs
from .engine.maia import OnnxMaia
from .engine.search import Searcher
from .history import History
from .model import Game
from .options import Options
from .ratings import of_game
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
    history: History | None = None,
) -> Any:
    pg = pgnfiles.of_game(game)
    ratings = pgnfiles.maia_ratings(game)
    own = pgnfiles.own_ratings(game.white_elo, game.black_elo)
    tree = Annotator(Searcher(engine, opts.depth, cancel, resume), maia, ratings, lambda r: of_game(r, game), own)
    tree.annotate(pg, mine=game.user_is_white)
    pgnfiles.note_end(pg)
    try:
        summary.add(pg, game, history or History([]), maia, ratings, summary.account_status)
    except Exception:  # the annotation is worth keeping without them
        log.exception("summing up %s failed", game.key)
    return pg


def open_engine(opts: Options):
    engine = chess.engine.SimpleEngine.popen_uci(opts.stockfish_path, **popen_kwargs())
    wanted = {"Threads": opts.engine_threads(), "Hash": opts.hash_mb}
    try:
        engine.configure({k: v for k, v in wanted.items() if k in engine.options})
    except BaseException:  # nobody else has it to close, and its thread would keep Python from exiting
        engine.close()
        raise
    return engine


def open_maia(opts: Options):
    return OnnxMaia(opts.maia_model, str(Path(opts.maia_model).parent / "lib"))


RESCALED = "comment_ratings_rescaled"  # the folder whose files `rescale.folder` went through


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
    engine_for: Callable[[Options], Any] | None = None,
) -> Result:
    """While `resume` is given and not set, the annotation waits. `on_file` is called with each file as it is written. `limit`: at most so many games (0 = all).
    `engine_for`: what gives the engine of each game, instead of a Stockfish of its own. Raises `http.Cancelled` when
    `cancel` is set."""
    cancel = cancel or threading.Event()
    res = Result()
    folder = Path(opts.pgn_dir).expanduser()
    if cache.get(RESCALED) != str(folder):
        changed, finished = rescale.folder(folder, cancel, resume, message)
        if finished:
            cache.set(RESCALED, str(folder))
        if changed:
            on_file(changed[-1])  # one word for all of them
    fetch(opts, cache, res, cancel, message, force)
    done = pgnfiles.existing(folder)
    games = my_games(opts, cache)
    todo = [g for g in games if pgnfiles.key(g) not in done]
    if limit:
        todo = todo[:limit]
    if not todo:
        return res
    if not opts.stockfish_path:
        raise RuntimeError("Stockfish is not set up")
    if not opts.maia_model:
        raise RuntimeError("Maia-3 is not set up")
    maia = open_maia(opts)
    history = History(games, folder)
    for i, game in enumerate(todo, start=1):
        if cancel.is_set():
            raise http.Cancelled()
        message(f"Annotating game {i} of {len(todo)}: {game.white} – {game.black}")
        try:
            with ExitStack() as stack:  # a new engine per game: one that died is not used for the next
                engine = (engine_for or open_engine)(opts)
                stack.callback(engine.close)
                annotated = annotate_one(game, opts, engine, maia, cancel, resume, history)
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
