"""Command line: `python -m knightly …`."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from .cache import SqliteCache
from .options import Options


def default_cache() -> str:
    base = os.environ.get("XDG_CACHE_HOME") or (
        os.environ.get("LOCALAPPDATA", "") if sys.platform == "win32" else os.path.expanduser("~/.cache")
    )
    return os.path.join(base, "knightly", "games.sqlite")


def options_of(args: argparse.Namespace) -> Options:
    stored = json.loads(Path(args.config).read_text()) if args.config else {}
    given = [("lichess", n) for n in args.lichess] + [("chesscom", n) for n in args.chesscom]
    given += [("pgn", n) for n in args.name]
    stored["accounts"] = [*stored.get("accounts", []), *({"source": s, "name": n} for s, n in given)]
    stored["pgn_paths"] = [*stored.get("pgn_paths", []), *args.pgn]
    for key, value in {
        "pgn_dir": args.out,
        "stockfish_path": args.stockfish,
        "maia_model": args.maia,
        "depth": args.depth,
    }.items():
        if value:
            stored[key] = value
    return Options.from_dict(stored)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="knightly")
    sub = ap.add_subparsers(dest="cmd", required=True)

    an = sub.add_parser("annotate", help="fetch your games and annotate them, newest first, one PGN file per game")
    an.add_argument("--lichess", action="append", default=[], help="your Lichess username (repeatable)")
    an.add_argument("--chesscom", action="append", default=[], help="your Chess.com username (repeatable)")
    an.add_argument("--pgn", action="append", default=[], help="a PGN file or folder with your games (repeatable)")
    an.add_argument("--name", action="append", default=[], help="your name in the PGN files' headers (repeatable)")
    an.add_argument("--out", default="", help="folder for the annotated games (default: ~/Knightly Review)")
    an.add_argument("--stockfish", default="", help="Stockfish path (default: the first one found)")
    an.add_argument("--maia", default="", help="the Maia-3 model (see download-maia)")
    an.add_argument("--depth", type=int, default=0, help="Stockfish depth (default 12)")
    an.add_argument("--games", type=int, default=0, help="stop after this many games (default: all)")
    an.add_argument("--cache", default=default_cache(), help="where downloaded games are kept")
    an.add_argument("--config", help="JSON file with the settings")

    eng = sub.add_parser("engines", help="list the Stockfish builds found on this computer")
    eng.add_argument("--dir", help="extra folder with downloaded engines")
    sub.add_parser("install-options", help="how to install Stockfish on this OS")
    dl = sub.add_parser("download-stockfish", help="download the official Stockfish build")
    dl.add_argument("dir")
    dm = sub.add_parser("download-maia", help="download the Maia-3 model, with onnxruntime and numpy for this Python")
    dm.add_argument("dir")

    args = ap.parse_args(argv)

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
    if args.cmd == "download-maia":
        from .engine.maia import download

        print(download(args.dir, progress=lambda w, d, t: print(f"\r{w}: {d}/{t} bytes", end="", file=sys.stderr)))
        return 0

    from . import http, walk

    opts = options_of(args)
    if not opts.accounts:
        print("say who you are: --lichess, --chesscom, or --pgn with --name", file=sys.stderr)
        return 2
    opts.stockfish_path = opts.stockfish_path or shutil.which("stockfish") or ""
    if not opts.stockfish_path:
        from .engine.discover import discover

        opts.stockfish_path = next((e.path for e in discover()), "")
    cache = SqliteCache(args.cache)
    try:
        res = walk.run(
            opts,
            cache,
            message=lambda m: print(m, file=sys.stderr),
            on_file=lambda p: print(p),
            force=True,
            limit=args.games,
        )
    except (http.Cancelled, KeyboardInterrupt):
        print("stopped; run it again to go on", file=sys.stderr)
        return 130
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 2
    finally:
        cache.close()
    for w in res.warnings:
        print(f"warning: {w}", file=sys.stderr)
    return 1 if res.warnings and not res.written else 0


if __name__ == "__main__":
    raise SystemExit(main())
