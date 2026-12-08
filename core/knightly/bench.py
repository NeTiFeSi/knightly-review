"""The benchmark of purpose metrics (#91): how long a player waits for cards, and how many cards a game costs.

It runs the stages as the add-on does (the `Supervisor`'s threads: a game's puzzles are made as soon as it is
annotated, not after every game is; the same stages, broker and cache) on frozen, anonymised PGN fixtures
(`tests/fixtures/bench/<label>.pgn`, one file per player, the player named `<label>`), with the default settings of
a new user, and times the notes as they enter the outbox.

Per player, two runs on one cache, which starts empty:

1. **cold**: every game but the newest. The time to the first note is what a new user waits for a card.
2. **last game**: the newest game is added, as when a game is played. The time to the first note made from that
   game is what a player waits after a game. `None` when that game gives no puzzle.

The counts (notes, cards, mistakes, tree notes) come from both runs' notes. A note is a *mistake* note when its
first card (`[%kr 1]`) is a move of the game itself, and a *tree* note when it is a position of a solution tree.

Timings depend on the machine: results are compared only between runs on the same one (`machine` in the output).
"""

from __future__ import annotations

import io
import json
import os
import platform
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import chess.pgn

from .cache import SqliteCache
from .config import Account, Config
from .notes import KR_TAG
from .supervisor import NOTE

__all__ = ["FIXTURES", "NoteEvent", "PlayerResult", "fixtures", "note_shape", "run_player", "summarise"]

NO_CAP = 1_000_000  # new cards per run: no limit (0 would mean none)
FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "bench"


@dataclass
class NoteEvent:
    """A note as it entered the outbox: seconds since its run started, and what it holds."""

    t: float
    run: str  # "cold" or "last"
    key: str
    new_cards: int
    date: str  # the Date header of a mistake note's game (the fixtures' dates are one per game); "" for a tree note
    kind: str  # "mistake" or "tree" (see note_shape)


@dataclass
class PlayerResult:
    label: str
    games: int
    ttfc_cold: float | None = None  # seconds to the first note of the cold run
    ttfc_last: float | None = None  # seconds to the first note of the newest game (any kind), in the last-game run
    cold_seconds: float = 0.0
    last_seconds: float = 0.0
    cold_finished: bool = False  # the cold run ended with nothing left to do (not out of time)
    notes: int = 0
    cards: int = 0
    mistakes: int = 0  # notes whose first card is a move of the game
    tree_notes: int = 0
    games_with_notes: int = 0
    stuck: bool = False  # a stage didn't stop: it may still search, so later timings would not compare
    events: list[NoteEvent] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def cards_per_game(self) -> float:
        return self.cards / self.games if self.games else 0.0

    @property
    def notes_per_mistake(self) -> float | None:
        return self.notes / self.mistakes if self.mistakes else None

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["cards_per_game"] = round(self.cards_per_game, 2)
        d["notes_per_mistake"] = None if self.notes_per_mistake is None else round(self.notes_per_mistake, 2)
        return d


def fixtures(folder: Path = FIXTURES) -> dict[str, list[chess.pgn.Game]]:
    """The fixture games by player label, oldest first (the order of the files)."""
    out: dict[str, list[chess.pgn.Game]] = {}
    for path in sorted(folder.glob("*.pgn")):
        games, f = [], io.StringIO(path.read_text(encoding="utf-8"))
        while (g := chess.pgn.read_game(f)) is not None:
            games.append(g)
        out[path.stem] = games
    return out


def note_shape(pgn: str) -> tuple[str, str]:
    """(the Date header of the note's game, "mistake" or "tree"). A mistake's note holds its game from the start,
    with the first card (`[%kr 1]`) on the game's own move; a tree note starts from a position (a `FEN` header)
    and carries no date of its game ("")."""
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        return "", "tree"
    if "FEN" in game.headers:
        return "", "tree"
    first = next((n for n in game.mainline() if _kr(n.comment) == 1), None)
    date = game.headers.get("Date", "")
    return (date, "mistake") if first is not None else ("", "tree")


def _kr(comment: str) -> int | None:
    m = KR_TAG.search(comment)
    return int(m.group(1)) if m else None


class _TimedCache(SqliteCache):
    """The cache, noting when each note enters the outbox."""

    def __init__(self, path: str | Path, on_note: Callable[[dict[str, Any]], None]):
        super().__init__(path)
        self._on_note = on_note

    def outbox_put(self, kind: str, data: Any) -> int:
        seq = super().outbox_put(kind, data)
        if kind == NOTE:
            self._on_note(data)
        return seq


def default_config(label: str, pgn_path: Path, stockfish: str) -> Config:
    """A new user's settings, with the fixture as their games: all of them (no look-back), no card cap and no
    time limit (the run goes until nothing is left). The play-out is on in a new user's cards (#87), so the add-on
    builds no solution trees."""
    cfg = Config()
    cfg.build.solution_trees = False
    cfg.extract.accounts = [Account("pgn", label)]
    cfg.extract.__post_init__()
    cfg.extract.pgn_paths = [str(pgn_path)]
    cfg.extract.history_days = 0
    cfg.engine.stockfish_path = stockfish
    cfg.build.max_new_cards = NO_CAP
    cfg.build.analysis_minutes = 0
    cfg.annotate.annotate_minutes = 0
    return cfg


def _write(path: Path, games: Iterable[chess.pgn.Game]) -> None:
    path.write_text("\n\n".join(str(g) for g in games) + "\n", encoding="utf-8")


def run_player(
    label: str,
    games: list[chess.pgn.Game],
    workdir: Path,
    stockfish: str,
    *,
    budget_minutes: float = 0,
    configure: Callable[[Config], None] | None = None,
    cancel: threading.Event | None = None,
    log: Callable[[str], None] = lambda _m: None,
    analyser_factory: Callable[..., Any] | None = None,
) -> PlayerResult:
    """The two runs for one player (see the module's docstring). `budget_minutes` limits each run (0 = none);
    `configure` changes the settings before both runs (an experiment); the cache is `workdir/<label>.sqlite`,
    started empty. `analyser_factory`: tests only (see `supervisor.Context`)."""
    res = PlayerResult(label=label, games=len(games))
    if len(games) < 2:
        res.warnings.append("needs at least two games")
        return res
    workdir.mkdir(parents=True, exist_ok=True)
    pgn_path = workdir / f"{label}.pgn"
    cache_path = workdir / f"{label}.sqlite"
    for suffix in ("", "-wal", "-shm"):
        Path(f"{cache_path}{suffix}").unlink(missing_ok=True)
    newest_date = games[-1].headers.get("Date", "")

    state = {"run": "cold", "t0": 0.0}

    def on_note(data: dict[str, Any]) -> None:
        if state["run"] == "stuck":
            return
        date, kind = note_shape(data.get("pgn", ""))
        ev = NoteEvent(
            t=round(time.monotonic() - state["t0"], 2),
            run=state["run"],
            key=data.get("key", ""),
            new_cards=int(data.get("new_cards", 0)),
            date=date,
            kind=kind,
        )
        res.events.append(ev)
        log(f"{label} {ev.run} +{ev.t:.0f}s {ev.kind} note ({ev.new_cards} cards)")

    cache = _TimedCache(cache_path, on_note)
    try:
        for run, subset in (("cold", games[:-1]), ("last", games)):
            _write(pgn_path, subset)
            os.utime(pgn_path)  # the PGN source reads a file again when its size or time changed
            cfg = default_config(label, pgn_path, stockfish)
            cfg.build.analysis_minutes = budget_minutes
            cfg.annotate.annotate_minutes = budget_minutes
            if configure:
                configure(cfg)
            state["run"], state["t0"] = run, time.monotonic()
            log(f"{label} {run}: {len(subset)} games")
            try:
                finished, warnings, cancelled, seconds = _threaded(cfg, cache, budget_minutes, cancel, analyser_factory)
            except Stuck as e:
                state["run"] = "stuck"  # its notes, if any come, are no run's
                res.stuck = True
                res.warnings.append(f"{run}: {e}; the player's runs stop here")
                break
            res.warnings += [f"{run}: {w}" for w in warnings]
            if run == "cold":
                res.cold_seconds, res.cold_finished = seconds, finished
            else:
                res.last_seconds = seconds
            if cancelled:
                res.warnings.append(f"{run}: cancelled")
                break
    finally:
        if state["run"] != "stuck":
            cache.close()  # (a stage still running keeps it, as it keeps the pool)

    cold = [e for e in res.events if e.run == "cold"]
    # The notes of the last-game run come from the newest game when the cold run left nothing to do; otherwise only
    # its mistake notes (dated) can be told apart, since a tree note carries no date.
    last_game = [e for e in res.events if e.run == "last" and (res.cold_finished or e.date == newest_date)]
    # notes come from several threads: the events need not be in time order
    res.ttfc_cold = min(e.t for e in cold) if cold else None
    res.ttfc_last = min(e.t for e in last_game) if last_game else None
    res.notes = len(res.events)
    res.cards = sum(e.new_cards for e in res.events)
    res.mistakes = sum(e.kind == "mistake" for e in res.events)
    res.tree_notes = res.notes - res.mistakes
    res.games_with_notes = len({e.date for e in res.events if e.kind == "mistake"})
    return res


class Stuck(RuntimeError):
    """A stage went on after its run was over: the player's other runs would share the cache with it."""


WORK = ("annotate", "select", "build")  # the stages whose work a run is finished with
STOP_SECONDS = 120  # for the stages to stop once a run is over


def _threaded(
    cfg: Config,
    cache: SqliteCache,
    budget_minutes: float,
    cancel: threading.Event | None,
    analyser_factory: Callable[..., Any] | None,
) -> tuple[bool, list[str], bool, float]:
    """One update the way the add-on runs it: the stages' threads, set off by an update, until none runs or is
    asked for, or `budget_minutes` (0: no limit) is over. Returns (finished: nothing left to do, warnings,
    cancelled, seconds). The notes stay in the outbox (the cache's puzzle records stand for the collection). As in the
    add-on, `build.max_new_cards` limits each build run, not the whole update."""
    from .engine.broker import Pool
    from .supervisor import Context, Supervisor
    from .update import _remembered

    pool = Pool(cfg)
    ctx = Context(
        cfg, cache, pool, threading.Event(), existing=lambda: _remembered(cache), analyser_factory=analyser_factory
    )
    warnings: list[str] = []
    failed: set[str] = set()

    def on_done(name: str, out: Any, error: str) -> None:
        # every run's: a stage may run several times in one update
        if out is not None:
            warnings.extend(out.warnings)
        if error and error != "cancelled":  # a cancel is the stop below: out of time or cancelled, told there
            warnings.append(f"{name} failed: {error}")
            failed.add(name)
        elif not error:
            failed.discard(name)  # a later run of it went through

    cfg.annotate.keep_annotating = False  # no annotating on at low priority: the run ends when the update's work does
    sup = Supervisor(ctx, on_done=on_done)
    t0 = time.monotonic()
    deadline = t0 + budget_minutes * 60 if budget_minutes > 0 else None
    cancelled = out_of_time = False
    try:
        sup.start(fetch=False)
        sup.update()
        while True:
            if cancel is not None and cancel.is_set():
                cancelled = True
                break
            again: list[str] = []
            if sup.idle:
                # A run can leave work (an annotation pass a few positions, as the other stages' searches fill some
                # meanwhile): run again what left work and moved on, as the one-shot update's rounds do.
                again = [n for n in WORK if (o := sup.state[n].last) is not None and o.more and o.progressed]
                if any(not sup.alive(n) for n in again):
                    warnings.append(f"a stage's thread ended: {', '.join(n for n in again if not sup.alive(n))}")
                    again = []
                if not again:
                    break  # done (checked before the deadline: work over just in time is not out of time)
            if deadline is not None and time.monotonic() >= deadline:
                out_of_time = True
                break
            if again:
                if deadline is not None:  # each stage's budget: what is left of the run, as the rounds give it
                    cfg.annotate.annotate_minutes = cfg.build.analysis_minutes = (deadline - time.monotonic()) / 60
                for name in again:
                    sup.trigger(name, manual=True)
            time.sleep(0.2)
    finally:
        elapsed = time.monotonic() - t0  # the run's time, not the stop's
        sup.stop(wait=STOP_SECONDS)  # every thread ended: none goes on into the next run, or with the pool closed
        stuck = sup.busy or sup.lingering
        if not stuck:
            pool.close()  # (a stage still running keeps it: its search would fail under it)
    if stuck:
        raise Stuck(f"a stage did not stop within {STOP_SECONDS} s")
    if out_of_time:
        warnings.append("out of time")
    work = [sup.state[n] for n in WORK]
    # finished: no stage failed, and the last run of each left nothing (a stage with nothing to do never ran)
    more = bool(failed) or any(st.last is not None and st.last.more for st in work)
    return not (cancelled or out_of_time or more), warnings, cancelled, round(elapsed, 1)


def machine(stockfish: str, threads: int) -> dict[str, Any]:
    """What the timings depend on."""
    from .engine.discover import probe_details

    cpu = platform.processor()
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    details = probe_details(stockfish)
    return {
        "host": platform.node(),
        "cpu": cpu,
        "cores": os.cpu_count(),
        "threads": threads,
        "os": f"{platform.system()} {platform.release()}",
        "stockfish": details[0] if details else stockfish,
    }


def busy() -> list[str]:
    """Reasons the machine is not idle enough for timings: other engines running (Linux), or a load average above
    one core. Timings taken while another Stockfish searches (the add-on's, for one) are not comparable."""
    out: list[str] = []
    proc = Path("/proc")
    if proc.is_dir():
        me = os.getpid()
        for d in proc.iterdir():
            if not d.name.isdigit() or int(d.name) == me:
                continue
            try:
                exe = (d / "cmdline").read_bytes().split(b"\0", 1)[0].decode(errors="replace")
            except OSError:
                continue
            if "stockfish" in Path(exe).name.lower():
                out.append(f"another Stockfish is running (pid {d.name}: {exe})")
    if hasattr(os, "getloadavg") and not out:
        load = os.getloadavg()[0]
        if load > 1.0:
            out.append(f"load average {load:.1f}")
    return out


def git_revision(repo: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "describe", "--always", "--dirty"], capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def summarise(results: list[PlayerResult], meta: dict[str, Any]) -> str:
    """A one-page Markdown summary, readable without knowing the code."""

    def secs(v: float | None) -> str:
        return "—" if v is None else f"{v:.0f} s"

    lines = [
        f"# Benchmark {meta.get('date', '')} ({meta.get('revision', '')})",
        "",
        (
            f"Machine: {meta['machine']['cpu']}, {meta['machine']['threads']} engine threads, "
            f"{meta['machine']['stockfish']}. Settings: a new user's defaults{meta.get('settings_note', '')}."
        ),
        "",
        (
            "| Player | Games | First card (new user) | First card after a game | Cards per game "
            "| Notes per mistake | Games with cards | Cold run | Finished |"
        ),
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        npm = r.notes_per_mistake
        lines.append(
            f"| {r.label} | {r.games} | {secs(r.ttfc_cold)} | {secs(r.ttfc_last)} | {r.cards_per_game:.1f} "
            f"| {'—' if npm is None else f'{npm:.1f}'} | {r.games_with_notes} | {r.cold_seconds / 60:.0f} min "
            f"| {'yes' if r.cold_finished else 'no'} |"
        )
    lines += [
        "",
        "- **First card (new user)**: seconds from an empty cache to the first note, all games but the newest.",
        (
            "- **First card after a game**: seconds from adding the newest game to the first note made from it "
            "(— when that game gives no puzzle)."
        ),
        (
            "- **Notes per mistake**: notes made for each mistake of the games (the mistake's note and its "
            "solution tree's)."
        ),
        "- Timings compare only between runs on the same machine.",
    ]
    warnings = [f"- {r.label}: {w}" for r in results for w in r.warnings]
    if warnings:
        lines += ["", "Warnings:", *warnings]
    return "\n".join(lines) + "\n"


def write_report(results: list[PlayerResult], meta: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    """`<out_dir>/runs/<date>-<revision>.json` (kept, so the history is in git) and `<out_dir>/latest.md`."""
    runs = out_dir / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    name = f"{meta['date']}-{meta['revision'] or 'local'}"
    data = {**meta, "players": [r.to_json() for r in results]}
    json_path = runs / f"{name}.json"
    json_path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    md_path = out_dir / "latest.md"
    md_path.write_text(summarise(results, meta), encoding="utf-8")
    return json_path, md_path
