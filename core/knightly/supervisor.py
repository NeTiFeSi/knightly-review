"""The stages side by side: one worker thread each, chained, sharing the engine pool, the cache and an outbox.

Each stage reads its input tables and writes its output tables (see `cache.py`), so it can run whenever its input
changed, alongside the others:

    extract ──▶ annotate ──▶ select ──▶ build ──▶ outbox ──▶ the collection (the add-on writes it)
       └──────▶ manage ───────────────────────────▶ outbox

- extract runs at start (`update_on_startup`), every `update_every_hours`, and by hand; when it ends, manage and
  annotate run;
- annotate searches, game by game (newest first, each from its last position back), every position of your
  games, your moves and your opponents', that has no annotation yet, for `annotate_minutes` per run; with `keep_annotating` it goes on at low priority
  until everything is annotated or `keep_annotating_hours` are up. Whenever it annotated something, select runs:
  as each of your games is annotated, so its puzzles don't wait for the end of the run;
- select turns the moves of each game annotated completely into candidates, game by game (the games the
  `skip_rules` leave out give none); when there are candidates, build runs;
- build makes the new cards the deck's queue lacks (`newcards.py`: today's and `new_card_days` more), in
  `analysis_minutes`: game by game, newest first, biggest loss first, up to each game's quotas
  (`max_puzzles_per_game`, and per game phase); it stops between games, so the last game gets all of its puzzles.
  Once it stops, the engine is annotate's again;
- manage refreshes and rebuilds the notes already in the collection, and lists the out-of-date ones.

Notes go to the outbox table; whoever owns the collection drains it (`Supervisor.snapshot` counts the notes
waiting there as in the collection). The engine is the shared pool (engine/broker.py): build's searches come
before annotate's. Build and manage both write notes, so they never run at the same time; select and build both
write the candidates, so they don't either.

`run_all` runs every stage once, one after another (the command line, tests).

Two processes may run the stages on one cache: the add-on, and the daemon (`knightly daemon`, which runs every
stage but manage, as it has no collection: it reads the notes the add-on publishes). They take turns (`Turn`):
the add-on comes first, and the daemon hands over after its current step and waits until Anki closes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import traceback
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import chess

from . import coverage, export, gamestats, http, newcards, notes, phases, puzzles, ratings, stats
from .cache import Cache, Candidate, fen_key
from .config import OTHER, QUOTA, Config
from .engine import maia
from .engine.analyse import Analyser
from .engine.broker import BACKFILL, BUILD, CONFIRM, PROCESS, SCAN, Pool
from .model import Game, NoteSpec
from .progress import Tracker
from .stages import extract, study
from .stages.annotate import MINE, OPPONENTS, THEIRS, Annotator, annotate_game, annotated, positions, scan_from_json
from .stages.budget import UNBOUNDED, Budget, Stop
from .stages.build import Builder
from .stages.candidates import Ledger, Quota, Selector
from .stages.manage import Manager
from .stages.report import Reporter

log = logging.getLogger(__name__)

STAGES = ("extract", "manage", "annotate", "select", "build", "study")
NEXT = {"extract": ("manage", "annotate", "study"), "annotate": ("select",), "select": ("build",)}
NOTE, SUSPEND = "note", "suspend"
IDLE_ENGINE_SECONDS = 60
TURN_KEY, WANT_KEY = "stages_turn", "stages_wanted"  # kv: who runs the stages; the add-on asking for its turn
TURN_SECONDS = 90  # a turn (and a wish for one) lapses this long after its owner stopped renewing it
TICK = 5  # the supervisor's timer, in seconds


class Turn:
    """Which process runs the stages on a cache: one at a time. `first` (the add-on) asks for the turn and gets
    it as soon as the holder lets go; the other (the daemon) takes it only while nobody asks, and gives it back
    when somebody does (`yield_now`)."""

    def __init__(self, cache: Cache, first: bool, owner: str = PROCESS, seconds: float = TURN_SECONDS):
        self.cache, self.first, self.owner, self.seconds = cache, first, owner, seconds

    def wanted(self) -> bool:
        """Another process asks for the turn."""
        v = self.cache.get(WANT_KEY)
        return bool(v) and v["owner"] != self.owner and v["until"] > time.time()

    def take(self, stop: threading.Event, poll: float = 1.0) -> bool:
        """Wait for the turn (renewing it when held already). False: `stop` was set first."""
        while True:
            if self.first:
                self.cache.claim(WANT_KEY, self.owner, self.seconds)
            if stop.is_set():  # never taken on the way out: nobody would renew or give it back
                return False
            if (self.first or not self.wanted()) and self.cache.claim(TURN_KEY, self.owner, self.seconds):
                return True
            if stop.wait(poll):
                return False

    def holding(self) -> bool:
        v = self.cache.get(TURN_KEY)
        return bool(v) and v["owner"] == self.owner and v["until"] > time.time()

    def renew(self) -> None:
        if self.first:
            self.cache.claim(WANT_KEY, self.owner, self.seconds)
        if self.holding():
            self.cache.claim(TURN_KEY, self.owner, self.seconds)

    def yield_now(self) -> bool:
        """The daemon holds the turn and the add-on asks for it."""
        return not self.first and self.wanted() and self.holding()

    def release(self) -> None:
        self.cache.unclaim(TURN_KEY, self.owner)
        if self.first:
            self.cache.unclaim(WANT_KEY, self.owner)


@dataclass
class Outcome:
    progressed: bool = False  # wrote something the next stages can use
    more: bool = False  # work left that this run's budget didn't cover
    summary: str = ""
    notes: list[NoteSpec] = field(default_factory=list)  # build, manage: the notes put in the outbox
    warnings: list[str] = field(default_factory=list)
    new_games: int = 0  # extract: the games that were new
    outdated: list[str] = field(default_factory=list)  # manage: notes this version can no longer maintain


@dataclass
class Context:
    """What every stage run gets."""

    cfg: Config
    cache: Cache
    pool: Pool
    cancel: threading.Event
    existing: Callable[[], dict[str, str] | None]  # the collection's notes, key → PGN (None: no collection)
    dismissed: Callable[[], frozenset[str]] = lambda: frozenset()  # keys the user dismissed on a card (#99)
    notes_lock: threading.Lock = field(default_factory=threading.Lock)
    candidates_lock: threading.Lock = field(default_factory=threading.Lock)  # select and build, one at a time
    progressed: Callable[[str], None] = lambda stage: None  # a running stage wrote something the next ones can use
    background: bool = False  # annotate: a low-priority pass after the first
    analyser_factory: Callable[..., Analyser] | None = None  # tests: (cfg, cache, cancel) → an analyser

    def analyser(self, tracker: Tracker, priority: int, scan_priority: int):
        if self.analyser_factory is not None:
            return self.analyser_factory(self.cfg, self.cache, self.cancel)
        return Analyser(
            self.cfg, self.cache, self.cancel, tracker, pool=self.pool, priority=priority, scan_priority=scan_priority
        )

    def snapshot(self) -> tuple[dict[str, str], bool]:
        """The notes on cards: the collection's, and those waiting in the outbox (newest version).

        The outbox is read first: a note drained between the two reads is then in the collection's notes, never
        in neither (a note missing from both would look deleted, and manage would drop its puzzle record)."""
        waiting = self.cache.outbox()
        got = self.existing()
        notes = dict(got or {})
        for _seq, kind, data in waiting:
            if kind == NOTE:
                notes[data["key"]] = data["pgn"]
        return notes, got is not None


def collection_state(
    cache: Cache, existing: dict[str, str], prune: bool = True, dismissed: frozenset[str] = frozenset()
) -> tuple[puzzles.Store, list[puzzles.Puzzle], set[str]]:
    """What is on cards already, from the collection's notes (note key → PGN): the puzzle records, the puzzles of
    this pipeline (found again by id: position and ply), and the position of every card (never made twice; cards
    from older versions count too). `prune`: puzzle records whose note is gone from the collection are dropped,
    so the puzzle may be made again (off when there is no collection to compare with). `dismissed`: the keys of
    the puzzles the user dismissed (#99): they stay as they are (never made again, their positions claimed), but
    they don't count toward a game's limit, so the next mistake takes their place."""
    store = puzzles.Store(cache)
    known: list[puzzles.Puzzle] = []
    claimed: set[str] = set()
    for key, pgn in existing.items():
        claimed |= set(notes.card_ids(pgn))
        if puzzles.parse_key(key):
            p = store.get(key) or puzzles.from_pgn(key, pgn)
            if p is not None and key not in dismissed:
                known.append(p)
    if prune:
        for key in store:
            if key not in existing:
                store.delete(key)
    return store, known, claimed


def _sides(cfg: Config) -> tuple[bool, ...]:
    return (True, False) if cfg.select.include_opponent else (True,)


def _games(ctx: Context):
    games = extract.games_of(ctx.cfg, ctx.cache)
    return games, stats.collect(games)


# --- the stages, one bounded run each


def run_extract(ctx: Context, tracker: Tracker, manual: bool = False) -> Outcome:
    tracker.stage("fetch", "Fetching games…")
    got = extract.run(
        ctx.cfg, ctx.cache, force=manual, cancel=ctx.cancel, message=lambda m: tracker.message(m, force=True)
    )
    n = got.new_games
    return Outcome(True, summary=f"{n} new game{'s' if n != 1 else ''}", warnings=got.warnings, new_games=n)


def run_annotate(ctx: Context, tracker: Tracker, manual: bool = False) -> Outcome:
    cfg, cache = ctx.cfg, ctx.cache
    # your games, newest first, both sides' moves
    games = coverage.distinct(extract.games_of(cfg, cache))
    work: list[tuple[Game, tuple[int, int | None]]] = [(g, (MINE, OPPONENTS)) for g in games]
    if cfg.study.compare_others and any(a.role == OTHER for a in cfg.extract.accounts):
        # after yours, other players' moves in their own games (seen from their side, their moves only)
        work += [(g, (THEIRS, None)) for g in extract.games_of(cfg, cache, role=OTHER)]
    have = cache.annotations()
    todo = sum(_unannotated(g, codes, have) for g, codes in work)
    if not todo:
        return Outcome(summary="every position is annotated")
    prio = BACKFILL if ctx.background else SCAN
    budget = Budget(cfg.annotate.annotate_minutes, UNBOUNDED)
    tracker.stage("analyse", f"Annotating {todo} positions, newest game first", total=todo, unit="positions")
    done = 0

    def tick() -> None:
        budget.tick()
        tracker.advance()

    with ctx.analyser(tracker, prio, prio) as an:
        try:
            for g, codes in work:
                tracker.position(f"{g.white} – {g.black}")
                n = annotate_game(an, cfg, g, codes, have, cache.put_annotation, tick)
                done += n
                if n and codes[0] == MINE:
                    # one of your games is annotated: its puzzles don't wait for the end of this run (a select
                    # asked for while one runs is run once after it, however many games finished meanwhile)
                    ctx.progressed("annotate")
        except Stop:
            pass
    left = todo - done
    out = Outcome(done > 0, left > 0, f"{done} positions annotated" + (f", {left} to go" if left else ""))
    if done and cfg.extract.export_dir and cfg.annotate.export_annotations:  # the export, with the new grades
        try:
            export.export_all(cache, cfg, cfg.extract.export_dir)
        except OSError as e:
            log.exception("exporting the games failed")
            out.warnings.append(f"PGN export: {e}")
    return out


def _close_cache(cache) -> None:
    """Close the calling thread's connection to `cache`, if it keeps one per thread (SqliteCache)."""
    close = getattr(cache, "close", None)
    if close is not None:
        close()


def _unannotated(g: Game, codes: tuple[int, int | None], have: dict) -> int:
    """How many positions of `g` the annotate stage still has to annotate."""
    board, n = chess.Board(), 0
    user = chess.WHITE if g.user_is_white else chess.BLACK
    for ply, u in enumerate(g.moves):
        code = codes[0] if board.turn == user else codes[1]
        if code is not None and board.legal_moves.count() > 1:
            n += not annotated(have.get((fen_key(board.fen()), ply, code)), {u})
        board.push_uci(u)
    return n


def _units_by_key(by_ply, ply: int, mine: bool):
    return {u.pos.key: u for u in positions(by_ply, ply, mine)}


class _Units:
    """The positions of the games, as the stages judge them (`Unit`), looked up by ply, side and position."""

    def __init__(self, by_ply):
        self.by_ply = by_ply
        self._at: dict[tuple[int, bool], dict] = {}

    def get(self, key: str, ply: int, mine: bool):
        at = self._at.get((ply, mine))
        if at is None:
            at = self._at[(ply, mine)] = _units_by_key(self.by_ply, ply, mine)
        return at.get(key)


def _moves(g: Game):
    """(ply, position, the board's fen key, the move) of each move of `g`."""
    board = chess.Board()
    for ply, move in enumerate(g.moves):
        yield ply, board, fen_key(board.fen()), move
        board.push_uci(move)


def _elo_method(cfg: Config) -> str:
    """Where the Elo of the skip rules comes from, when the `elo` rule is on: Maia-3, or "" (the ACPL formula)."""
    if "elo" not in cfg.select.skip_rules:
        return ""
    return maia.method(cfg.engine.maia_model, cfg.engine.maia_python)


def _select_fingerprint(cfg: Config) -> str:
    return cfg.fingerprint("annotate", "select") + _elo_method(cfg)


class _MaiaElo:
    """The Elo of your play in each game from Maia-3, for the `elo` skip rule: kept in the cache per game, the
    model opened on first need. When it can't run, the ACPL formula stands in (with a warning)."""

    def __init__(self, cfg: Config, cache, have: dict, cancel: threading.Event):
        self.cfg, self.cache, self.have, self.cancel = cfg, cache, have, cancel
        self.method = _elo_method(cfg)
        self.maia = None
        self.error = ""

    def of(self, g: Game) -> Callable[[], float | None] | None:
        """The estimate of `g`, asked lazily; None: none from Maia (the formula decides)."""
        return (lambda: self._get(g)) if self.method else None

    def _get(self, g: Game) -> float | None:
        key = f"maia_elo:{self.method}:{g.key}"
        hit = self.cache.get(key)
        if hit is not None:
            return hit["elo"]
        if self.maia is None and not self.error:
            try:
                eng = self.cfg.engine
                self.maia = maia.open_maia(eng.maia_model, eng.maia_python, threads=2)
            except Exception as e:
                log.exception("Maia-3 could not start")
                self.error = f"Maia-3 could not start ({e}): the Elo comes from the ACPL formula"
        if self.maia is None:
            return gamestats.play(g, self.have).elo
        if self.cancel.is_set():
            raise http.Cancelled()
        elo = maia.estimate_elo(g, self.maia)
        self.cache.set(key, {"elo": elo})
        return elo

    def close(self) -> None:
        if self.maia is not None:
            self.maia.close()


def run_select(ctx: Context, tracker: Tracker, manual: bool = False) -> Outcome:
    with ctx.candidates_lock:  # build's rows stay as build read them
        return _select(ctx, tracker)


def _select(ctx: Context, tracker: Tracker) -> Outcome:
    cfg, cache = ctx.cfg, ctx.cache
    fp = _select_fingerprint(cfg)
    if cache.get("candidates_settings") != fp:  # what counts as a candidate changed: judge them all again
        cache.clear_candidates()
        cache.set("candidates_settings", fp)
    existing, have_collection = ctx.snapshot()
    if not have_collection:  # what is on cards is unknown: no candidate can be told apart from them
        return Outcome(summary="no collection")
    have = cache.annotations()
    # Game by game, newest first (the annotate stage's order): a game gives its candidates as soon as it is
    # annotated completely, whatever the state of the others.
    games = [g for g in coverage.distinct(extract.games_of(cfg, cache)) if coverage.is_complete(g, have)]
    units = _Units(stats.collect(games))
    cache.clear_pending_candidates()  # judged again, against what is on cards now
    _store, known, claimed = collection_state(cache, existing, prune=False, dismissed=ctx.dismissed())
    selector = Selector(cfg, Ledger.of(known, claimed))
    sides = _sides(cfg)
    rows: list[Candidate] = []
    used = 0
    elo = _MaiaElo(cfg, cache, have, ctx.cancel)
    try:
        site = ratings.site_of(cfg.select.skip_elo_site, games)
        skipped = {g.key for g in games if gamestats.skips(g, have, cfg.select, elo.of(g), site)}
    finally:
        elo.close()
    for g in games:
        if g.key in skipped:
            continue  # this game gets no puzzles (`select.skip_rules`)
        used += 1
        user = chess.WHITE if g.user_is_white else chess.BLACK
        division = stats.division(tuple(g.moves))
        for ply, board, key, move in _moves(g):
            mine = board.turn == user
            u = units.get(key, ply, mine) if mine in sides else None
            if u is None or not selector.open([u], ply):
                continue
            u.scan = u.scan or scan_from_json(have[(key, ply, int(mine))][1])
            loss = u.losses().get(move, 0.0)
            if selector.passes(loss):
                phase = phases.phase_at(division, ply)
                rows.append(Candidate(g.key, ply, g.end_ts, key, mine, phase, move, loss))
    added = cache.add_candidates(rows)
    pending = len(cache.candidates())
    tracker.message(f"Candidates: {added} new, {pending} waiting", force=True)
    out = Outcome(
        pending > 0, summary=f"{added} new candidates from {used} game{'s' if used != 1 else ''}; {pending} waiting"
    )
    if elo.error:
        out.warnings.append(elo.error)
    return out


def round_numbers(configured: int, made: list[int]) -> list[int]:
    """The rounds of one run (#138): round n gives each game its n-th card. Rounds start at the least made of the
    games being built plus one, so a game with none is not held back by one with many. No limit (-1): one round
    with no cap. `made`: the cards each game being built has now."""
    if configured < 0:
        return [-1]
    start = min(made) + 1 if made else 1
    return list(range(start, configured + 1))


def run_rounds(rows: list, numbers: list[int], attempt: Callable[[object, int], bool]) -> list:
    """Try every row in each round, in order. `attempt(row, n)` returns False when round `n` blocks the row, which
    then stays open for the next round. Returns the rows that no round could take."""
    open_rows = list(rows)
    for n in numbers:
        open_rows = [r for r in open_rows if not attempt(r, n)]
    return open_rows


def _puzzles_of(g: Game, ledger: Ledger) -> Counter[str]:
    """The puzzles `g` has on cards already, by game phase: a puzzle at one of its positions about the move it
    played there (a puzzle several games reached counts for each of them)."""
    division = stats.division(tuple(g.moves))
    out: Counter[str] = Counter()
    for ply, board, _key, move in _moves(g):
        p = ledger.known.get(puzzles.puzzle_id(board.fen(), ply))
        if p is not None and p.played == move:
            out[phases.phase_at(division, ply)] += 1
    return out


def run_build(ctx: Context, tracker: Tracker, manual: bool = False) -> Outcome:
    with ctx.candidates_lock:
        return _build(ctx, tracker)


def _build(ctx: Context, tracker: Tracker) -> Outcome:
    cfg, cache = ctx.cfg, ctx.cache
    cache.uncap_candidates()  # the quotas are judged again on every run
    pending = cache.candidates()
    if not pending:
        return Outcome(summary="no candidates")
    with ctx.notes_lock:
        existing, have_collection = ctx.snapshot()
        if not have_collection:
            return Outcome(summary="no collection")
        want = newcards.target(cfg, cache)
        if want <= 0:
            return Outcome(summary=f"enough new cards waiting; {len(pending)} candidates waiting")
        store, known, claimed = collection_state(cache, existing, prune=False, dismissed=ctx.dismissed())
        ledger = Ledger.of(known, claimed)
        selector = Selector(cfg, ledger)
        games, by_ply = _games(ctx)
        by_key = {g.key: g for g in games}
        units = _Units(by_ply)
        have = cache.annotations()
        budget = Budget(cfg.build.analysis_minutes, want, between_games=True)
        out = Outcome()
        with ctx.analyser(tracker, CONFIRM, BUILD) as an:
            builder: Builder

            def on_note(spec: NoteSpec) -> None:
                cache.outbox_put(NOTE, spec.to_json())
                out.notes.append(spec)

            report = Reporter(tracker, budget, True, lambda: builder.cards)
            builder = Builder(
                games,
                an,
                cfg,
                store,
                ledger,
                Annotator(an, cfg, tracker),
                budget,
                report,
                tracker,
                existing=existing,
                on_note=on_note,
            )
            report.stage("Making puzzles", len(pending), "candidates", f"depth {cfg.annotate.sf_depth}, every move")

            # Rounds (#138): round n gives every game its n-th card, newest game first. A row whose round is blocked
            # (its game's limit, or a phase) waits for a later round and does not hold back the others.
            def made_of(key: str) -> int:
                g = by_key.get(key)
                return sum(_puzzles_of(g, ledger).values()) if g is not None else 0

            numbers = round_numbers(cfg.select.max_puzzles_per_game, [made_of(k) for k in {r.game for r in pending}])
            last_game: list[str] = []

            def attempt(r: Candidate, n: int) -> bool:
                """Try one candidate in round `n`: True when it is decided, False when the round blocks it."""
                if builder.cards >= budget.want and (not last_game or last_game[0] != r.game):
                    raise Stop()  # enough new cards: between games, so the game in hand gets its cards
                last_game[:] = [r.game]
                g = by_key.get(r.game)
                if g is None:
                    cache.set_candidate(r.game, r.ply, "skipped")  # the game is gone
                    return True
                quota = Quota(replace(cfg.select, max_puzzles_per_game=n), _puzzles_of(g, ledger))
                if not quota.allows(r.phase):
                    return False
                budget.tick()
                u = units.get(r.fen_key, r.ply, r.mine)
                row = have.get((r.fen_key, r.ply, int(r.mine)))
                if u is None or row is None or r.move not in u.played or not selector.open([u], r.ply):
                    cache.set_candidate(r.game, r.ply, "skipped")  # gone with its games, or on a card now
                    return True
                u.scan = scan_from_json(row[1])
                before = builder.found
                builder.confirm(u, r.ply, r.move, g)
                cache.set_candidate(r.game, r.ply, "made" if builder.found > before else "rejected")
                return True

            try:
                for r in run_rounds(pending, numbers, attempt):  # no round could take it: its limits are full
                    cache.set_candidate(r.game, r.ply, "capped")
            except Stop:  # an unfinished candidate stays pending: the next run makes the notes it is missing
                pass
        left = len(cache.candidates())
        out.progressed, out.more = bool(out.notes), left > 0
        out.summary = f"{builder.cards} new card{'s' if builder.cards != 1 else ''}; {left} candidates waiting"
        return out


def run_manage(ctx: Context, tracker: Tracker, manual: bool = False) -> Outcome:
    cfg, cache = ctx.cfg, ctx.cache
    with ctx.notes_lock:
        existing, have_collection = ctx.snapshot()
        if not have_collection:
            return Outcome(summary="no collection")
        games, _ = _games(ctx)
        fp = _manage_fingerprint(cfg, existing, games)
        if not manual and cache.get("manage_last") == fp:
            return Outcome(summary="nothing changed")
        store, known, claimed = collection_state(cache, existing, prune=True, dismissed=ctx.dismissed())
        ledger = Ledger.of(known, claimed)
        budget = Budget(cfg.build.analysis_minutes, cfg.build.max_new_cards)
        out = Outcome()
        with ctx.analyser(tracker, BUILD, BUILD) as an:
            builder: Builder

            def on_note(spec: NoteSpec) -> None:
                cache.outbox_put(NOTE, spec.to_json())
                out.notes.append(spec)

            report = Reporter(tracker, budget, True, lambda: builder.cards)
            builder = Builder(
                games,
                an,
                cfg,
                store,
                ledger,
                Annotator(an, cfg, tracker),
                budget,
                report,
                tracker,
                existing=existing,
                on_note=on_note,
            )
            manager = Manager(builder, cfg, budget, report, tracker, extract.stored_urls(cfg, cache))
            finished = True
            try:
                manager.run()
            except Stop:
                finished = False
            outdated = manager.outdated()
        if cfg.manage.suspend_outdated and outdated:
            cache.outbox_put(SUSPEND, outdated)
        if finished and not out.notes and not builder.unconfirmed:
            cache.set("manage_last", fp)
        out.progressed, out.more = bool(out.notes), not finished
        out.outdated = outdated
        out.summary = f"{len(out.notes)} notes updated, {len(outdated)} out of date"
        return out


def run_study(ctx: Context, tracker: Tracker, manual: bool = False) -> Outcome:
    """Guess-the-move cards from other players' games (stages/study.py), up to `study.guess_cards` per run."""
    cfg, cache = ctx.cfg, ctx.cache
    if cfg.study.guess_cards <= 0 or not any(a.role == OTHER for a in cfg.extract.accounts):
        return Outcome(summary="no other players' games to study")
    fp = cfg.fingerprint("annotate", "study")
    if cache.get("guesses_settings") != fp:  # what makes a card changed: judge every position again
        cache.clear_guesses()
        cache.set("guesses_settings", fp)
    with ctx.notes_lock:
        existing, have_collection = ctx.snapshot()
        if not have_collection:
            return Outcome(summary="no collection")
        # Positions on a card already (a puzzle of yours, say) are not made again.
        claimed = {k for key, pgn in existing.items() if not notes.is_guess_key(key) for k in notes.card_ids(pgn)}
        judged = cache.guesses()
        todo = [
            s
            for s in study.spots(cfg, cache)
            if s.key not in existing
            and s.fen_key not in claimed
            and judged.get(s.key) != "rejected"  # made: its card was deleted, or never arrived; made again
        ]
        if not todo:
            return Outcome(summary="no new positions to study")
        budget = Budget(cfg.build.analysis_minutes, cfg.study.guess_cards)
        out = Outcome()
        done = 0
        tracker.stage(
            "cards", f"Judging {len(todo)} positions of other players' games", total=len(todo), unit="positions"
        )
        with ctx.analyser(tracker, BUILD, BUILD) as an:
            try:
                for s in todo:
                    budget.tick()
                    spec = study.build(s, an, cfg)
                    if spec is None:
                        cache.set_guess(s.key, "rejected")
                    else:
                        cache.outbox_put(NOTE, spec.to_json())
                        cache.set_guess(s.key, "made")
                        out.notes.append(spec)
                    done += 1
                    tracker.advance()
                    if len(out.notes) >= cfg.study.guess_cards:
                        break
            except Stop:
                pass
        made = len(out.notes)
        out.progressed = made > 0
        out.more = done < len(todo)
        out.summary = f"{made} guess-the-move card{'s' if made != 1 else ''}"
        return out


def _manage_fingerprint(cfg: Config, existing: dict[str, str], games) -> str:
    blob = json.dumps(
        [
            puzzles.RULES,
            cfg.fingerprint("manage", "annotate", "select"),
            cfg.build.solution_trees,  # the repair leaves tree notes alone without trees
            sorted(existing.items()),
            sorted(g.key for g in games),
        ]
    )
    return hashlib.sha256(blob.encode()).hexdigest()


def _quotas(cfg: Config) -> list:
    return [getattr(getattr(cfg, section), k) for section, k in sorted(QUOTA)]


WORKERS: dict[str, Callable[[Context, Tracker, bool], Outcome]] = {
    "extract": run_extract,
    "manage": run_manage,
    "annotate": run_annotate,
    "select": run_select,
    "build": run_build,
    "study": run_study,
}


# --- the supervisor


@dataclass
class StageState:
    name: str
    tracker: Tracker = field(default_factory=Tracker)
    running: bool = False
    last: Outcome | None = None
    error: str = ""
    finished_at: float = 0.0


class Supervisor:
    def __init__(
        self,
        ctx: Context,
        *,
        on_done: Callable[[str, Outcome | None, str], None] | None = None,
        on_start: Callable[[str, Tracker], None] | None = None,
        workers: dict[str, Callable[[Context, Tracker, bool], Outcome]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        stages: tuple[str, ...] = STAGES,
        turn: Turn | None = None,
    ):
        """`on_start(stage, tracker)`: as a stage run starts, with the tracker it reports to; `on_done(stage,
        outcome, error)`: after it (both on that stage's thread). `stages`: the ones this supervisor runs (the
        others are never triggered). `turn`: taken before each run, when another process may run the stages
        on the same cache."""
        self.ctx = ctx
        self.on_done = on_done or (lambda *a: None)
        self.on_start = on_start or (lambda *a: None)
        self.workers = dict(workers or WORKERS)
        self.clock = clock
        self.stages = tuple(n for n in STAGES if n in stages)
        self.turn = turn
        self.state = {name: StageState(name) for name in self.stages}
        self._wake = {name: threading.Event() for name in self.stages}
        self._pending: set[str] = set()  # asked for or running (see `idle`)
        self._alive: set[str] = set()  # the stages whose thread (of the current start) serves
        self._pending_lock = threading.Lock()
        self._manual = dict.fromkeys(self.stages, False)
        self._threads: list[threading.Thread] = []
        self._stopped: list[threading.Thread] = []  # threads stop() woke that had not ended: start() waits for them
        self._generation = 0  # one per start(): a thread of an earlier one leaves the pending runs alone
        self._stopping = threading.Event()
        self.keep_until = 0.0  # keep annotating until this time (monotonic); 0 = not keeping on
        self.tick = TICK  # seconds between the timer's checks (tests make it shorter)
        ctx.progressed = self._progressed

    # --- running one stage
    def run_stage(self, name: str, manual: bool = False, *, guard: bool = False) -> Outcome | None:
        """Run one stage now, on this thread. Returns None when it failed or was cancelled. `guard`: a callback
        that fails is logged, not raised (a stage's thread goes on serving)."""
        call = self._call if guard else (lambda callback, *args: callback(*args))
        st = self.state[name]
        st.running, st.error = True, ""
        st.tracker = Tracker()
        out: Outcome | None = None
        try:
            call(self.on_start, name, st.tracker)
        except BaseException:
            st.running = False  # the caller's callback failed: raised to it, the stage not marked running for good
            raise
        try:
            out = self.workers[name](self.ctx, st.tracker, manual)
        except http.Cancelled:
            st.error = "cancelled"
        except Exception as e:  # one stage failing doesn't stop the others
            log.exception("stage %s failed", name)
            st.error = f"{e}"
            traceback.print_exc()
        finally:
            st.running, st.last, st.finished_at = False, out, self.clock()
        call(self.on_done, name, out, st.error)
        return out

    @staticmethod
    def _call(callback: Callable, *args) -> None:
        """A caller's callback: one that fails is logged, and the stage's thread goes on serving."""
        try:
            callback(*args)
        except Exception:
            log.exception("a stage callback failed")

    def run_all(self, manual: bool = False) -> dict[str, Outcome | None]:
        """Every stage once, in order (no threads)."""
        return {name: self.run_stage(name, manual) for name in self.stages}

    # --- threads
    def start(self, fetch: bool = True) -> None:
        """One thread per stage, plus the timer that fetches games (`fetch`: now too, with `update_on_startup`)."""
        if self._threads:
            return
        # The threads of an earlier start end first (stop() woke them; a stage stops at its next search): two
        # threads never share a stage's state. (The add-on makes a new Supervisor instead of starting one again.)
        # Each start has its own stop event and generation; on a restart the wakes stop() set are cleared, so
        # nothing runs unasked.
        restart = self._generation > 0
        for th in self._stopped:
            th.join()
        self._stopped = []
        if restart:
            # stop() set the old cancel event: the new runs would end at their first search
            self.ctx.cancel = threading.Event()
        self._generation += 1
        self._stopping = stopping = threading.Event()
        with self._pending_lock:
            if restart:  # the wakes stop() set; a first start keeps what was asked for before it
                for e in self._wake.values():
                    e.clear()
                self._manual = dict.fromkeys(self.stages, False)
            self._pending = {n for n, e in self._wake.items() if e.is_set()}
            self._alive = set(self.stages)
        if self.turn is not None:
            self.turn.renew()  # the add-on asks for the turn from now on, not only when a stage first runs
        for name in self.stages:
            th = threading.Thread(
                target=self._loop, args=(name, self._generation, stopping), name=f"knightly-{name}", daemon=True
            )
            th.start()
            self._threads.append(th)
        th = threading.Thread(target=self._timer, args=(stopping,), name="knightly-timer", daemon=True)
        th.start()
        self._threads.append(th)
        if fetch and self.ctx.cfg.extract.update_on_startup:
            self.trigger("extract")
        self._keep_on()

    def _keep_on(self) -> None:
        """Keep on annotating from now, as the settings say (after a cancel, from the next update)."""
        ann = self.ctx.cfg.annotate
        if not ann.keep_annotating:
            self.keep_until = 0.0
        else:
            hours = ann.keep_annotating_hours
            self.keep_until = self.clock() + hours * 3600 if hours > 0 else float("inf")

    @property
    def keeping(self) -> bool:
        """Annotating goes on by itself: allowed now, and the last pass left work."""
        last = self.state["annotate"].last
        return self.clock() < self.keep_until and last is not None and last.more

    def reconfigure(self, cfg: Config) -> None:
        """New settings, for the next runs (a running stage finishes with the ones it started with). The
        stages whose settings changed run again; games are fetched only when the games' settings changed."""
        old, self.ctx.cfg = self.ctx.cfg, cfg
        self.ctx.pool.reconfigure(cfg)
        self._keep_on()
        if old.fingerprint("extract") != cfg.fingerprint("extract"):
            self.trigger("extract")  # and every stage after it
            return
        if old.fingerprint("annotate", "select", "build") != cfg.fingerprint(
            "annotate", "select", "build"
        ) or _elo_method(old) != _elo_method(cfg):
            for name in ("annotate", "select", "build"):
                self.trigger(name)
        elif _quotas(old) != _quotas(cfg):
            self.trigger("build")  # the capped candidates may fit now
        if (
            old.fingerprint("manage", "annotate", "select") != cfg.fingerprint("manage", "annotate", "select")
            or old.build.solution_trees != cfg.build.solution_trees
        ):  # the repair skips tree notes without trees
            self.trigger("manage")
        if old.fingerprint("annotate", "study") != cfg.fingerprint("annotate", "study"):
            self.trigger("study")
        if cfg.study.compare_others and not old.study.compare_others:
            self.trigger("annotate")  # their moves, for the statistics

    def hand_over(self) -> None:
        """Give the turn to the process asking for it: stop what runs now, and run it again once the turn is
        back (keeping on annotating as before)."""
        running = [name for name, st in self.state.items() if st.running]
        keep = self.keep_until
        self.cancel_running()
        self.keep_until = keep
        if self.turn is not None:
            self.turn.release()
        for name in running:
            self.trigger(name)

    def trigger(self, name: str, manual: bool = False) -> None:
        """Run `name` as soon as its thread is free (a run already asked for is not repeated)."""
        if name not in self._wake:
            return
        with self._pending_lock:
            self._manual[name] = self._manual[name] or manual
            if name in self._alive and not self._stopping.is_set():  # pending only while a thread will run it
                self._pending.add(name)
            self._wake[name].set()

    def _progressed(self, name: str) -> None:
        """`name`, still running, wrote something: the stages after it may run now."""
        for nxt in NEXT.get(name, ()):
            self.trigger(nxt)

    def update(self) -> None:
        """Everything, now: fetch games, then every stage after it (and keep on annotating again)."""
        self._keep_on()
        self.trigger("extract", manual=True)

    def cancel_running(self, wait: float = 10) -> None:
        """Stop what is running now, and keeping on annotating until the next update or new settings; the
        threads stay, ready for the next run."""
        self.keep_until = 0.0
        cancel = self.ctx.cancel
        cancel.set()
        end = time.monotonic() + wait
        while self.busy and time.monotonic() < end:
            time.sleep(0.05)
        self.ctx.cancel = threading.Event()

    def stop(self, wait: float | None = 0) -> None:
        """Stop the threads; a running stage stops at its next search or download. `wait`: seconds to wait for
        them (None: until they ended)."""
        self._stopping.set()
        self.ctx.cancel.set()
        for e in self._wake.values():
            e.set()
        if wait is None:
            for th in self._threads:
                th.join()
        elif wait:
            end = time.monotonic() + wait
            for th in self._threads:
                th.join(max(0.0, end - time.monotonic()))
        self._stopped += [th for th in self._threads if th.is_alive()]
        self._threads = []
        if wait is None:
            with self._pending_lock:
                self._pending.clear()  # the threads have ended: nothing asked for will run
        if self.turn is not None and not self.busy:
            self.turn.release()

    @property
    def busy(self) -> bool:
        return any(s.running for s in self.state.values())

    @property
    def lingering(self) -> bool:
        """A thread a stop() woke has not ended yet."""
        self._stopped = [th for th in self._stopped if th.is_alive()]
        return bool(self._stopped)

    def alive(self, name: str) -> bool:
        """`name` has a thread serving it."""
        with self._pending_lock:
            return name in self._alive

    @property
    def idle(self) -> bool:
        """No stage runs and none is asked for: what an update set off is over (the threads wait for the next)."""
        with self._pending_lock:
            return not self._pending and not self.busy

    def _loop(self, name: str, generation: int, stopping: threading.Event) -> None:
        try:
            self._serve(name, stopping)
        finally:
            with self._pending_lock:
                if generation == self._generation:  # the thread is gone: nothing asked of it will run
                    self._alive.discard(name)
                    self._pending.discard(name)
            _close_cache(self.ctx.cache)  # this thread's connection: an open file can't be removed on Windows

    def _serve(self, name: str, stopping: threading.Event) -> None:
        wake = self._wake[name]
        while not stopping.is_set():
            wake.wait()
            if stopping.is_set():
                return
            wake.clear()
            if self.turn is not None and not self.turn.take(stopping):
                return
            try:
                self._step(name)
            finally:
                self._settle(name)

    def _step(self, name: str) -> None:
        """One run of `name`, and the runs it sets off."""
        with self._pending_lock:
            manual, self._manual[name] = self._manual[name], False
        self.ctx.background = name == "annotate" and self.state[name].last is not None and not manual
        out = self.run_stage(name, manual, guard=True)
        if out is None:
            return
        # select also runs once a session after annotate, with or without new annotations: the candidates of
        # the last session (a select stopped as Anki closed, a build that ran out of budget) go on
        select = self.state.get("select")
        first = name == "annotate" and select is not None and select.last is None
        if name == "extract" or out.progressed or first:
            for nxt in NEXT.get(name, ()):
                self.trigger(nxt)
        if name == "annotate" and out.more and self.clock() < self.keep_until:
            self.trigger("annotate")  # keep annotating, at low priority

    def _settle(self, name: str) -> None:
        """`name` ran, and the runs it asked for are pending: it is no longer pending, unless asked for again."""
        with self._pending_lock:
            if not self._wake[name].is_set():
                self._pending.discard(name)

    def _timer(self, stopping: threading.Event) -> None:
        try:
            self._tick(stopping)
        finally:
            _close_cache(self.ctx.cache)

    def _tick(self, stopping: threading.Event) -> None:
        last = self.clock()
        while not stopping.wait(self.tick):
            if self.turn is not None:
                if self.turn.yield_now():
                    self.hand_over()
                else:
                    self.turn.renew()
            self.ctx.pool.reap(IDLE_ENGINE_SECONDS)  # an idle Stockfish gives its memory back
            hours = self.ctx.cfg.extract.update_every_hours
            if hours > 0 and self.clock() - last >= hours * 3600:
                last = self.clock()
                self.trigger("extract")
