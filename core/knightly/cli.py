"""Command line: `python -m knightly …`. Handy for power users, debugging and tests."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import threading
from pathlib import Path

from .cache import SqliteCache
from .config import Account, Config
from .progress import Tracker, describe


def default_cache() -> str:
    base = os.environ.get("XDG_CACHE_HOME") or (
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "knightly")
        if sys.platform == "win32"
        else os.path.expanduser("~/.cache")
    )
    return os.path.join(base, "knightly", "cache.sqlite")


class _Bars:
    """tqdm bars on a terminal (stage, and one per engine in use), refreshed from the tracker's snapshots a few
    times a second. Needs `tqdm`; without it (or off a terminal) the plain message lines are printed."""

    def __init__(self, tracker: Tracker):
        self.tracker, self.stop_ev = tracker, threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.bars: dict = {}
        try:
            from tqdm import tqdm

            self.tqdm = tqdm
        except ImportError:
            self.tqdm = None

    def start(self) -> None:
        if self.tqdm:
            self.thread.start()

    def stop(self) -> None:
        self.stop_ev.set()
        if self.tqdm:
            self.thread.join(1)
            for b in self.bars.values():
                b.close()

    def _bar(self, key: str, position: int):
        if key not in self.bars:
            self.bars[key] = self.tqdm(total=1, position=position, leave=False, bar_format="{desc} {bar} {postfix}")
        return self.bars[key]

    def _loop(self) -> None:
        while not self.stop_ev.wait(0.2):
            d = describe(self.tracker.snapshot())
            top = self._bar("stage", 0)
            top.set_description_str((d["message"] or "…")[:90])
            top.total, top.n = 1000, int(1000 * (d["stage_ratio"] or 0))
            top.set_postfix_str(f"{d['stage']} · {d['found']} · {d['elapsed']}")
            top.refresh()
            for i, (kind, e) in enumerate(d["engines"].items(), start=1):
                b = self._bar(kind, i)
                b.set_description_str(f"{e['label']:<14}")
                b.total, b.n = 1000, int(1000 * (e["ratio"] or 0))
                b.set_postfix_str(f"{e['detail']} · {e['counts']}")
                b.refresh()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="knightly")
    sub = ap.add_subparsers(dest="cmd", required=True)

    up = sub.add_parser("update", help="fetch, analyse and write note specs as JSON")
    up.add_argument("--lichess", action="append", default=[], help="your Lichess username (repeatable)")
    up.add_argument("--chesscom", action="append", default=[], help="your Chess.com username (repeatable)")
    up.add_argument("--pgn", action="append", default=[], help="a PGN file or folder to read games from (repeatable)")
    up.add_argument("--export", default="", help="folder to write every account's games to as PGN")
    up.add_argument("--stockfish", default="", help="Stockfish path (default: the first one found)")
    up.add_argument("--depth", type=int, help="Stockfish depth, every move searched (default 13)")
    up.add_argument("--cache", default=default_cache())
    up.add_argument("--config", help="JSON file with Config fields")
    up.add_argument("--minutes", type=float, help="engine time for this run; 0 = until enough cards are found")
    up.add_argument("--max-cards", type=int)
    up.add_argument("--days", type=int, help="look back this many days; 0 = all time")
    up.add_argument("--out", default="-", help="output JSON file ('-' = stdout)")

    dm = sub.add_parser("daemon", help="fetch, annotate and make puzzles in the background, for the Anki add-on to add")
    dm.add_argument("--addon", required=True, help="the Knightly Review add-on's folder in Anki's addons21")

    stp = sub.add_parser("stats", help="write the statistics of your games as an HTML page")
    stp.add_argument("--addon", required=True, help="the Knightly Review add-on's folder in Anki's addons21")
    stp.add_argument("--out", default="knightly-statistics.html")

    bn = sub.add_parser("bench", help="the benchmark of purpose metrics (#91) on the anonymised fixtures")
    bn.add_argument("players", nargs="*", help="fixture labels (default: all)")
    bn.add_argument("--stockfish", default="", help="Stockfish path (default: the first one found)")
    bn.add_argument("--workdir", default=os.path.join(os.path.dirname(default_cache()), "bench"))
    bn.add_argument("--games", type=int, default=0, help="only the newest N games of each player (0 = all)")
    bn.add_argument("--minutes", type=float, default=0, help="engine time limit per run (0 = until done)")
    bn.add_argument("--out", default="", help="report folder (default: docs/bench in the repository)")
    bn.add_argument("--busy-ok", action="store_true", help="run even if another Stockfish is running (timings off)")

    mc = sub.add_parser("mcp", help="engine checks with the project's definitions, as an MCP server over stdio")
    mc.add_argument("--addon", help="the add-on's folder: its settings, and its cache read (not written)")
    mc.add_argument("--cache", default=os.path.join(os.path.dirname(default_cache()), "checks.sqlite"))
    mc.add_argument("--write-cache", action="store_true", help="write searches into the add-on's cache too")
    mc.add_argument("--stockfish", default="", help="Stockfish path (default: the settings', else the first found)")
    mc.add_argument(
        "--threads", type=int, help="Stockfish threads (default 2: the add-on keeps the CPU; 0 = half the cores)"
    )
    mc.add_argument("--wait", type=float, help="seconds to wait for another process's search (default 60)")

    eng = sub.add_parser("engines", help="list the Stockfish builds found on this computer")
    eng.add_argument("--dir", help="extra folder with downloaded engines")

    inst = sub.add_parser("install-options", help="how to install Stockfish on this OS")
    dl = sub.add_parser("download-stockfish", help="download the official Stockfish build")
    dl.add_argument("dir")
    del inst

    args = ap.parse_args(argv)

    if args.cmd == "daemon":
        import signal

        from . import daemon

        stop = threading.Event()
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
        try:
            return daemon.run(args.addon, stop)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
    if args.cmd == "stats":
        from . import daemon as daemon_mod
        from .dashboard import collect, render

        try:
            addon = daemon_mod.AddonFolder(args.addon)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        cache = SqliteCache(addon.cache_path)
        try:
            Path(args.out).write_text(render(collect(addon.config(), cache)), encoding="utf-8")
        finally:
            cache.close()
        print(args.out)
        return 0
    if args.cmd == "bench":
        return _bench(args)
    if args.cmd == "mcp":
        return _mcp(args)
    if args.cmd == "engines":
        from .engine.discover import discover

        for e in discover(args.dir):
            print(f"{e.name}\t{e.found_in}\t{e.path}")
        return 0
    if args.cmd == "install-options":
        from .engine.install import package_options

        for o in package_options():
            print(f"{o.manager}\t{o.command}\t{'can run for you' if o.argv else 'needs admin'}")
        return 0
    if args.cmd == "download-stockfish":
        from .engine.install import download_stockfish

        print(download_stockfish(args.dir, progress=lambda d, t: print(f"\r{d}/{t} bytes", end="", file=sys.stderr)))
        return 0

    from . import update
    from .engine.discover import discover

    cfg = Config.from_dict(json.loads(Path(args.config).read_text()) if args.config else {})
    cfg.extract.accounts += [Account("lichess", n) for n in args.lichess] + [
        Account("chesscom", n) for n in args.chesscom
    ]
    cfg.extract.__post_init__()  # drop duplicates
    cfg.extract.pgn_paths += args.pgn
    cfg.extract.export_dir = args.export or cfg.extract.export_dir
    if args.minutes is not None:
        cfg.build.analysis_minutes = args.minutes
    if args.max_cards is not None:
        cfg.build.max_new_cards = args.max_cards
    if args.days is not None:
        cfg.extract.history_days = args.days
    if args.depth is not None:
        cfg.annotate.sf_depth = args.depth
    cfg.engine.stockfish_path = args.stockfish or cfg.engine.stockfish_path
    if not cfg.engine.stockfish_path:
        found = discover()
        if not found:
            print("Stockfish not found; pass --stockfish", file=sys.stderr)
            return 2
        cfg.engine.stockfish_path = found[0].path
    if not cfg.extract.has_games():
        print("pass --lichess, --chesscom or --pgn", file=sys.stderr)
        return 2

    def progress(stage: str, done: int, total: int, msg: str) -> None:
        if stage != "positions":  # one per position: too chatty for a terminal
            print(f"[{stage}] {msg}", file=sys.stderr)

    view = _Bars(Tracker()) if sys.stderr.isatty() else None
    if view:
        progress = lambda *a: None
        view.start()
    try:
        res = update.run(
            cfg,
            SqliteCache(args.cache),
            progress=progress,
            on_tracker=(lambda t: setattr(view, "tracker", t)) if view else None,
        )
    finally:
        if view:
            view.stop()
    out = {
        "new_games": res.new_games,
        "analysed_positions": res.analysed_positions,
        "new_cards": res.new_cards,
        "cancelled": res.cancelled,
        "finished": res.finished,
        "warnings": res.warnings,
        "notes": [n.to_json() for n in res.notes],
    }
    text = json.dumps(out, indent=2)
    if args.out == "-":
        print(text)
    else:
        Path(args.out).write_text(text)
    return 0


def _bench(args: argparse.Namespace) -> int:
    import datetime

    from . import bench
    from .config import Engine
    from .engine.discover import discover

    stockfish = args.stockfish or next((e.path for e in discover()), "")
    if not stockfish:
        print("Stockfish not found; pass --stockfish", file=sys.stderr)
        return 2
    reasons = bench.busy()
    if reasons and not args.busy_ok:
        print(
            "the machine is busy, timings would not compare:",
            *reasons,
            "(--busy-ok runs anyway)",
            sep="\n  ",
            file=sys.stderr,
        )
        return 3
    players = bench.fixtures()
    unknown = [p for p in args.players if p not in players]
    if unknown:
        print(f"unknown players: {', '.join(unknown)} (known: {', '.join(players)})", file=sys.stderr)
        return 2
    chosen = args.players or sorted(players, key=lambda p: int(p.rsplit("-", 1)[-1]) if p[-1].isdigit() else 0)
    repo = Path(__file__).resolve().parents[2]
    meta = {
        "date": datetime.datetime.now(datetime.UTC).date().isoformat(),
        "revision": bench.git_revision(repo),
        "machine": bench.machine(stockfish, Engine().engine_threads()),
        "games_per_player": args.games or "all",
        "minutes_per_run": args.minutes,
        "busy": reasons,
    }
    if args.games or args.minutes:
        meta["settings_note"] = f"; {args.games or 'all'} games per player, {args.minutes or 'no'} minute limit per run"
    out_dir = Path(args.out) if args.out else repo / "docs" / "bench"
    results = []
    for label in chosen:
        games = players[label][-args.games :] if args.games else players[label]
        results.append(
            bench.run_player(
                label,
                games,
                Path(args.workdir),
                stockfish,
                budget_minutes=args.minutes,
                log=lambda m: print(m, file=sys.stderr, flush=True),
            )
        )
        # written after every player, so a long run shows its results as they come
        json_path, md_path = bench.write_report(results, meta, out_dir)
        if results[-1].stuck:
            print(f"{label}: a stage did not stop; the other players are not run", file=sys.stderr)
            break
    print(md_path.read_text())
    print(json_path, file=sys.stderr)
    return 0


def _mcp(args: argparse.Namespace) -> int:
    import importlib.util

    from . import checks, mcp_server
    from .cache import SCHEMA_VERSION
    from .engine.discover import discover

    if importlib.util.find_spec("mcp") is None:
        print("the MCP server needs the mcp package: pip install 'knightly[mcp]'", file=sys.stderr)
        return 2

    if args.write_cache and not args.addon:
        print("--write-cache writes into the add-on's cache: give --addon", file=sys.stderr)
        return 2
    threads = checks.DEFAULT_THREADS if args.threads is None else args.threads
    if threads < 0:
        print("--threads: 0 (half the cores) or more", file=sys.stderr)
        return 2
    if args.wait is not None and args.wait < 0:
        print("--wait: seconds, 0 or more", file=sys.stderr)
        return 2
    try:
        cache, cfg = _mcp_cache(args, checks, SCHEMA_VERSION)
    except (ValueError, sqlite3.Error, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    if cache is None:
        return 2
    saved = cfg.engine.stockfish_path if os.path.isfile(cfg.engine.stockfish_path or "") else ""
    cfg.engine.stockfish_path = args.stockfish or saved or next((e.path for e in discover()), "")
    if not cfg.engine.stockfish_path:
        cache.close()
        print("Stockfish not found; pass --stockfish", file=sys.stderr)
        return 2
    cfg.engine.threads = threads
    wait = checks.DEFAULT_WAIT if args.wait is None else args.wait
    mcp_server.serve(checks.Checker(cfg, cache, wait=wait))
    return 0


def _mcp_cache(args: argparse.Namespace, checks, schema: int):
    """(cache, settings) of the MCP server; (None, settings) after saying why there is none."""
    if not args.addon:
        return SqliteCache(args.cache), Config()
    from . import daemon as daemon_mod

    addon = daemon_mod.AddonFolder(args.addon)
    cfg = addon.config()
    found = checks.schema_of(addon.cache_path)
    if args.write_cache:
        # SqliteCache migrates (and drops searches) when its schema differs: never do that to the add-on's.
        if found != schema:
            print(
                f"--write-cache needs the add-on's cache at schema {schema}; {addon.cache_path} has "
                f"{found if found is not None else 'none (missing)'}. Update the add-on, or run without "
                "--write-cache (read-only).",
                file=sys.stderr,
            )
            return None, cfg
        return checks.SchemaGuard(addon.cache_path), cfg
    if found != schema:
        what = "no add-on cache yet" if found is None else f"the add-on's cache is at schema {found}"
        print(f"note: {what} ({addon.cache_path}); it is read once it is at schema {schema}", file=sys.stderr)
    return checks.Overlay(SqliteCache(args.cache), checks.ReadOnlyCache(addon.cache_path)), cfg


if __name__ == "__main__":
    raise SystemExit(main())
