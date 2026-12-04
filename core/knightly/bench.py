"""The benchmark of purpose metrics (#91): how long a player waits for cards, and how many cards a game costs.

It runs the real one-shot update (`update.run`: the same stages, broker and cache as the add-on) on frozen,
anonymised PGN fixtures (`tests/fixtures/bench/<label>.pgn`, one file per player, the player named `<label>`),
with the default settings of a new user, and times the notes as they enter the outbox.

Per player, two runs on one cache, which starts empty:

1. **cold**: every game but the newest. The time to the first note is what a new user waits for a card.
2. **last game**: the newest game is added, as when a game is played. The time to the first note made from that
   game is what a player waits after a game. `None` when that game gives no puzzle.

The counts (notes, cards, mistakes, tree notes) come from both runs' notes. A note is a *mistake* note when its
first card (`[%kr 1]`) is a move of the game itself, and a *tree* note when it is a position of a solution tree.

A tree limit (`tree_minutes`) stops growing a mistake's solution tree once that much time went into it; the notes
the tree found by then are made, and the cut is counted (`trees_cut`). It is the benchmark's own (the pipeline has
no such limit): without it, one tree can take hours and hold every later card back.

Timings depend on the machine: results are compared only between runs on the same one (`machine` in the output).
"""

from __future__ import annotations

import contextlib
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
    trees_cut: int = 0  # solution trees stopped by the tree limit (their notes so far are made)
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
    time limit (the run goes until nothing is left)."""
    cfg = Config()
    cfg.extract.accounts = [Account("pgn", label)]
    cfg.extract.__post_init__()
    cfg.extract.pgn_paths = [str(pgn_path)]
    cfg.extract.history_days = 0
    cfg.engine.stockfish_path = stockfish
    cfg.build.max_new_cards = NO_CAP
    cfg.build.analysis_minutes = 0
    cfg.annotate.annotate_minutes = 0
    return cfg


def override(cfg: Config, settings: dict[str, str]) -> None:
    """Set settings by their flat names (as the add-on's config writes them: `small_base`, `sf_depth`…), the
    value converted to the type of the default. Raises KeyError for an unknown name."""
    import dataclasses

    for name, raw in settings.items():
        for section in dataclasses.fields(cfg):
            sec = getattr(cfg, section.name)
            if dataclasses.is_dataclass(sec) and name in {f.name for f in dataclasses.fields(sec)}:
                old = getattr(sec, name)
                if isinstance(old, bool):
                    value: Any = raw.lower() in ("1", "true", "yes", "on")
                elif isinstance(old, (int, float, str)):
                    value = type(old)(raw)
                else:
                    value = json.loads(raw)
                setattr(sec, name, value)
                break
        else:
            raise KeyError(name)


def _write(path: Path, games: Iterable[chess.pgn.Game]) -> None:
    path.write_text("\n\n".join(str(g) for g in games) + "\n", encoding="utf-8")


class _TreeTimeout(Exception):
    pass


@contextlib.contextmanager
def tree_limit(minutes: float, on_cut: Callable[[], None]):
    """While inside, a mistake's solution tree stops growing `minutes` after it started (0 = no limit): the
    searches it asks for after that raise, the growth unwinds, and the decisions found so far are kept."""
    if minutes <= 0:
        yield
        return
    from . import follow
    from .stages import build, manage

    class LimitedTree(follow.Tree):
        def __init__(self, *a: Any, **k: Any) -> None:
            super().__init__(*a, **k)
            self._t0 = time.monotonic()  # the mistake's two trees share the limit
            self._growing = False
            self._cut = False

        def grow(self, *a: Any, **k: Any) -> None:
            if self._cut:
                return
            self._growing = True
            try:
                super().grow(*a, **k)
            except _TreeTimeout:
                self._cut = True
                on_cut()
            finally:
                self._growing = False

        def _look(self, board: chess.Board, solver_to_move: bool) -> Any:
            if self._growing and time.monotonic() - self._t0 > minutes * 60:
                raise _TreeTimeout()
            return super()._look(board, solver_to_move)

        def _full(self, board: chess.Board) -> Any:
            if self._growing and time.monotonic() - self._t0 > minutes * 60:
                raise _TreeTimeout()
            return super()._full(board)

    saved = build.Tree, manage.Tree
    build.Tree = manage.Tree = LimitedTree
    try:
        yield
    finally:
        build.Tree, manage.Tree = saved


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
    tree_minutes: float = 0,
) -> PlayerResult:
    """The two runs for one player (see the module's docstring). `budget_minutes` limits each run (0 = none);
    `configure` changes the settings before both runs (an experiment); the cache is `workdir/<label>.sqlite`,
    started empty. `tree_minutes`: the tree limit (see the module's docstring). `analyser_factory`: tests only (see `update.run`)."""
    from . import update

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

    def on_cut() -> None:
        res.trees_cut += 1
        log(f"{label} {state['run']} +{time.monotonic() - state['t0']:.0f}s tree cut at {tree_minutes:g} min")

    cache = _TimedCache(cache_path, on_note)
    try:
        with tree_limit(tree_minutes, on_cut):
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
                out = update.run(cfg, cache, cancel=cancel, analyser_factory=analyser_factory)
                seconds = round(time.monotonic() - state["t0"], 1)
                res.warnings += [f"{run}: {w}" for w in out.warnings]
                if run == "cold":
                    res.cold_seconds, res.cold_finished = seconds, out.finished
                else:
                    res.last_seconds = seconds
                if out.cancelled:
                    res.warnings.append(f"{run}: cancelled")
                    break
    finally:
        cache.close()

    cold = [e for e in res.events if e.run == "cold"]
    # The notes of the last-game run come from the newest game when the cold run left nothing to do; otherwise only
    # its mistake notes (dated) can be told apart, since a tree note carries no date.
    last_game = [e for e in res.events if e.run == "last" and (res.cold_finished or e.date == newest_date)]
    res.ttfc_cold = cold[0].t if cold else None
    res.ttfc_last = last_game[0].t if last_game else None
    res.notes = len(res.events)
    res.cards = sum(e.new_cards for e in res.events)
    res.mistakes = sum(e.kind == "mistake" for e in res.events)
    res.tree_notes = res.notes - res.mistakes
    res.games_with_notes = len({e.date for e in res.events if e.kind == "mistake"})
    return res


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
            "| Notes per mistake | Games with cards | Cold run | Finished | Trees cut |"
        ),
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        npm = r.notes_per_mistake
        lines.append(
            f"| {r.label} | {r.games} | {secs(r.ttfc_cold)} | {secs(r.ttfc_last)} | {r.cards_per_game:.1f} "
            f"| {'—' if npm is None else f'{npm:.1f}'} | {r.games_with_notes} | {r.cold_seconds / 60:.0f} min "
            f"| {'yes' if r.cold_finished else 'no'} | {r.trees_cut} |"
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
        (
            "- **Trees cut**: solution trees stopped by the benchmark's tree limit "
            f"({meta.get('tree_minutes') or 'none'} min; the notes found by then are made)."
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
