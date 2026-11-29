"""The one-shot update (`knightly update`): the stages of the supervisor run in turn until nothing is left to do.

Extract fetches the games once. Then a round runs manage, annotate, select and build, and rounds repeat while they
make progress. The run ends when nothing is left, when `build.analysis_minutes` is used up (0: no limit), or when
`build.max_new_cards` cards are made; or it is cancelled. The notes come back as specs (`UpdateResult.notes`) and
leave the outbox, so the caller writes them. There is no collection file here: the puzzle records the cache keeps
stand in for it (`_remembered`), so a note made once is kept up to date, not made again.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from . import puzzles
from .cache import Cache
from .config import Config
from .engine.analyse import Analyser
from .engine.broker import Pool
from .model import NoteSpec
from .progress import Tracker, legacy_listener
from .supervisor import NOTE, Context, Outcome, Supervisor

ROUND = ("manage", "annotate", "select", "build")


@dataclass
class UpdateResult:
    notes: list[NoteSpec] = field(default_factory=list)  # new notes, and old ones whose Notes field changed
    new_games: int = 0
    analysed_positions: int = 0  # annotations added in this run (rows that were new)
    new_cards: int = 0
    cancelled: bool = False
    finished: bool = False  # nothing left to do, rather than out of time or cards
    outdated: list[str] = field(default_factory=list)  # notes this version can no longer maintain (keys)
    warnings: list[str] = field(default_factory=list)


def run(
    cfg: Config,
    cache: Cache,
    *,
    progress: Callable[[str, int, int, str], None] | None = None,
    on_tracker: Callable[[Tracker], None] | None = None,
    cancel: threading.Event | None = None,
    fetch: bool = True,
    existing: dict[str, str] | None = None,
    analyser_factory: Callable[..., Analyser] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> UpdateResult:
    """`progress(stage, done, total, message)`: the older progress calls. `on_tracker(tracker)`: each stage's tracker,
    as it starts (the caller may show it). `fetch`: False skips the download (the games in the cache are used).
    `existing`: the collection's notes (note key → PGN), when there is one to compare with; None: the puzzle records
    the cache keeps stand in for it. `analyser_factory`: tests only, see `Context`."""
    res = UpdateResult()
    minutes = cfg.build.analysis_minutes
    cap = cfg.build.max_new_cards
    deadline = clock() + minutes * 60 if minutes > 0 else None
    annotated_before = len(cache.annotations())
    pool = Pool(cfg)

    def on_start(name: str, tracker: Tracker) -> None:
        if on_tracker:
            on_tracker(tracker)
        if progress:
            tracker.listen(legacy_listener(progress))

    ctx = Context(
        cfg=cfg,
        cache=cache,
        pool=pool,
        cancel=cancel or threading.Event(),
        existing=(lambda: dict(existing)) if existing is not None else (lambda: _remembered(cache)),
        analyser_factory=analyser_factory,
    )
    sup = Supervisor(ctx, on_start=on_start)
    try:
        if fetch:
            got = sup.run_stage("extract", manual=True)
            if got is not None:
                res.new_games = got.new_games
                res.warnings += got.warnings
        _rounds(sup, cfg, res, deadline, cap, clock)
        for name in ("extract", *ROUND):
            state = sup.state[name]
            if state.error == "cancelled":
                res.cancelled = True
            elif state.error:
                res.warnings.append(f"{name} failed: {state.error}")
        res.cancelled = res.cancelled or ctx.cancel.is_set()
    finally:
        pool.close()
    res.analysed_positions = max(0, len(cache.annotations()) - annotated_before)
    _drain(cache, res)
    res.new_cards = sum(n.new_cards for n in res.notes)
    return res


def _rounds(sup: Supervisor, cfg: Config, res: UpdateResult, deadline: float | None, cap: int, clock) -> None:
    while True:
        more = annotated = made = False
        for name in ROUND:
            if sup.ctx.cancel.is_set():
                return
            left = None
            if deadline is not None:
                left = (deadline - clock()) / 60
                if left <= 0:
                    return  # out of time: not finished
            # each stage's budget is what is left of the run (0 = no limit, when the run has none)
            cfg.annotate.annotate_minutes = left or 0
            cfg.build.analysis_minutes = left or 0
            out: Outcome | None = sup.run_stage(name, manual=True)
            if out is None:
                return  # failed or cancelled: reported by run()
            res.warnings += out.warnings
            if name == "manage":
                res.outdated = out.outdated or res.outdated  # a manage run that skipped finds none new
            elif name == "annotate":
                annotated = out.progressed
                more = more or out.more
            elif name == "select" and "games annotated" in out.summary:
                res.warnings.append(out.summary)  # the spread needs more games: say so
            elif name == "build":
                made = bool(out.notes)
                more = more or out.more
                if cap and _made(sup.ctx.cache) >= cap:
                    return  # enough cards for this run
        if not annotated and not made:
            res.finished = not more  # no work moved on: nothing left, or stuck
            return


def _remembered(cache: Cache) -> dict[str, str]:
    """The notes made before, as the cache keeps them: the puzzle records (key → PGN). They stand in for the
    collection, so a puzzle made once is not made again; in the add-on the collection plays this part."""
    store = puzzles.Store(cache)
    return {p.key: p.pgn for p in (store.get(k) for k in store) if p is not None and p.pgn}


def _made(cache: Cache) -> int:
    """The new cards waiting in the outbox."""
    return sum(data.get("new_cards", 0) for _seq, kind, data in cache.outbox() if kind == NOTE)


def _drain(cache: Cache, res: UpdateResult) -> None:
    """The notes leave the outbox, into the result: the caller writes them (there is no collection to write to).
    Notes left by an earlier run that stopped before it drained are included."""
    items = [(seq, data) for seq, kind, data in cache.outbox() if kind == NOTE]
    res.notes = [NoteSpec(**data) for _seq, data in items]
    if items:
        cache.outbox_done([seq for seq, _data in items])
