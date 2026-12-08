"""Accuracy budget (#93): how deep must the full search of a card's first move be for what the card teaches?

Every card root of the bench fixtures (#91) at three levels is graded (`checks.Checker.grade`, the product's own
rules) at depths 10, 13, 16 and 20; depth 20 is the reference (`--depths 20,24 --reference 24` checks it). Per
level, phase and depth it reports:
- **same accepted set**: the accepted moves equal the reference's;
- **same teaching**: the reference's best move is accepted, and no move the reference calls ? or ?? is;
- the NAG of the played move and of the reference's best move, as the reference has them;
- the time of the full search (kept next to each depth's cache, so a re-run reports it too);
- the **clear puzzles** (`select.clear`, as each depth sees them): how many stay, and their teaching agreement.
  The criterion decided in #93: ≥ 98 % same teaching there.

Solution trees are left out: play-out cards (#87) replace them.

    python tools/accuracy_budget.py extract ~/.cache/knightly/bench-81b   # the roots, once: committed
    python tools/accuracy_budget.py run                                   # hours; cached per depth, re-runnable

`extract` reads the cards a bench run made (`candidates` with status `made`, the player's own moves) and writes
`tests/fixtures/bench/accuracy-roots.json`: FEN, played move, level, phase. `run` writes
`docs/bench/accuracy-budget.{json,md}`.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import chess

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from knightly import bench, checks, phases
from knightly.cache import SqliteCache, fen_key
from knightly.config import Config
from knightly.engine.discover import discover

LEVELS = ("bench-850", "bench-1500", "bench-2200")  # beginner, club, strong (#93)
DEPTHS = (10, 13, 16, 20)
REFERENCE = 20
THRESHOLD = 98.0  # % root agreement, decided in #93
ROOTS = CORE / "tests" / "fixtures" / "bench" / "accuracy-roots.json"
OUT = CORE.parent / "docs" / "bench"


def extract(runs: Path) -> list[dict]:
    """The card roots of a bench run's caches (`<runs>/<label>.sqlite`), with their phase from the fixture game."""
    fixtures = bench.fixtures()
    roots = []
    for label in LEVELS:
        db = sqlite3.connect(f"file:{runs / (label + '.sqlite')}?mode=ro", uri=True)
        cols = {r[1] for r in db.execute("PRAGMA table_info(candidates)")}
        move = "move" if "move" in cols else "json_extract(tries, '$[0][0]')"  # bench-81b's caches predate #85
        rows = db.execute(
            f"SELECT fen_key, ply, {move} FROM candidates WHERE status='made' AND mine=1 ORDER BY ply, fen_key"
        ).fetchall()
        db.close()
        where: dict[tuple[str, int], str] = {}  # (fen key, ply) → phase, from the fixture games
        for game in fixtures[label]:
            moves = [m.uci() for m in game.mainline_moves()]
            division = phases.divide(moves)
            b = chess.Board()
            for ply, u in enumerate(moves):
                where.setdefault((fen_key(b.fen()), ply), phases.phase_at(division, ply))
                b.push_uci(u)
        for key, ply, played in rows:
            roots.append(
                {
                    "level": label,
                    "fen": f"{key} 0 {ply // 2 + 1}",
                    "ply": ply,
                    "played": played,
                    "phase": where.get((key, ply), "?"),
                }
            )
    return roots


def run(roots: list[dict], workdir: Path, stockfish: str, threads: int, log, depths=DEPTHS) -> dict:
    """Every root graded at every depth (a cache per depth: a re-run searches nothing again)."""
    results: dict[int, dict[str, dict]] = {}
    for depth in depths:
        timings_path = workdir / f"timings-d{depth}.json"
        timings = json.loads(timings_path.read_text(encoding="utf-8")) if timings_path.exists() else {}
        cfg = Config()
        cfg.engine.stockfish_path, cfg.engine.threads = stockfish, threads
        cache = SqliteCache(workdir / f"accuracy-d{depth}.sqlite")
        checker = checks.Checker(cfg, cache, wait=3600)
        results[depth] = {}
        try:
            for i, r in enumerate(roots):
                t0 = time.monotonic()
                cached = cache.get_eval(fen_key(r["fen"]), min_effort=depth) is not None
                g = checker.grade(r["fen"], depth)
                results[depth][r["fen"]] = {
                    "accepted": sorted(m["uci"] for m in g["moves"] if m["accepted"]),
                    "nags": {m["uci"]: m["nag"] for m in g["moves"]},
                    "losses": {m["uci"]: m["loss"] for m in g["moves"]},
                    "mates": any((m.get("mate") or 0) > 0 for m in g["moves"]),
                    "best": g["moves"][0]["uci"],
                    "depth": g["depth"],
                    "seconds": timings.get(r["fen"]) if cached else round(time.monotonic() - t0, 2),
                }
                if not cached:
                    timings[r["fen"]] = results[depth][r["fen"]]["seconds"]
                    timings_path.write_text(json.dumps(timings, indent=0) + "\n", encoding="utf-8")
                log(f"d{depth} {i + 1}/{len(roots)} {r['level']} {time.monotonic() - t0:.1f}s")
        finally:
            checker.close()
    return results


def teaches_the_same(got: dict, ref: dict) -> bool:
    """What the card teaches is unchanged: the reference's best move is accepted, and no move the reference calls ?
    or ?? (a loss over 10) is. Moves near the good-move threshold may come and go."""
    accepted = set(got["accepted"])
    return ref["best"] in accepted and all(ref["losses"].get(u, 100.0) <= 10 for u in accepted)


def is_clear(got: dict, played: str, cfg: Config) -> bool:
    """A card at this depth: the played move loses more than `min_loss`, and the answers are clear (`select.clear`'s
    rule, a forced mate always clear). `build_card`'s `decided` check isn't applied: no root here is decided."""
    gm, gap = cfg.annotate.good_move, cfg.select.clear_gap
    losses = got["losses"]
    if losses.get(played, 0.0) <= cfg.select.min_loss or not got["accepted"] or played in got["accepted"]:
        return False  # no puzzle at all (build_card); `decided` positions aren't told apart here
    return got.get("mates", False) or not any(u != played and gm < v < gap for u, v in losses.items())


def summarise(roots: list[dict], results: dict[int, dict[str, dict]], depths=DEPTHS, reference=REFERENCE) -> dict:
    """Agreement with the reference, per level and phase and depth. Roots whose reference search stopped short of
    its depth (a forced mate's lines end early) are left out."""
    ref = results[reference]
    left_out = [r["fen"] for r in roots if ref[r["fen"]]["depth"] < reference]
    roots = [r for r in roots if r["fen"] not in left_out]

    def rows(group: list[dict]) -> dict[int, dict]:
        out = {}
        for depth in depths:
            got = results[depth]
            n = len(group)
            same_set = sum(got[r["fen"]]["accepted"] == ref[r["fen"]]["accepted"] for r in group)
            same_played = sum(
                got[r["fen"]]["nags"].get(r["played"]) == ref[r["fen"]]["nags"].get(r["played"]) for r in group
            )
            best = [ref[r["fen"]]["best"] for r in group]
            same_best = sum(got[r["fen"]]["nags"].get(b) == ref[r["fen"]]["nags"].get(b) for r, b in zip(group, best))
            same_teaching = sum(teaches_the_same(got[r["fen"]], ref[r["fen"]]) for r in group)
            secs = [got[r["fen"]]["seconds"] for r in group if got[r["fen"]]["seconds"] is not None]
            out[depth] = {
                "roots": n,
                "root_agreement": round(100 * same_set / n, 1) if n else None,
                "teaching_agreement": round(100 * same_teaching / n, 1) if n else None,
                "played_nag_agreement": round(100 * same_played / n, 1) if n else None,
                "best_nag_agreement": round(100 * same_best / n, 1) if n else None,
                "mean_seconds": round(sum(secs) / len(secs), 2) if secs else None,
                "timed": len(secs),
            }
        return out

    by_level = {lv: rows([r for r in roots if r["level"] == lv]) for lv in LEVELS}
    by_phase = {
        (lv, ph): rows(g)
        for lv in LEVELS
        for ph in (phases.OPENING, phases.MIDDLEGAME, phases.ENDGAME)
        if (g := [r for r in roots if r["level"] == lv and r["phase"] == ph])
    }
    differ = [
        {
            "level": r["level"],
            "phase": r["phase"],
            "fen": r["fen"],
            "depth": d,
            "accepted": results[d][r["fen"]]["accepted"],
            "reference": ref[r["fen"]]["accepted"],
        }
        for d in depths
        if d != reference
        for r in roots
        if results[d][r["fen"]]["accepted"] != ref[r["fen"]]["accepted"]
    ]
    cfg = Config()

    def clear_rows(group: list[dict]) -> dict[int, dict]:
        out = {}
        for depth in depths:
            got = results[depth]
            kept = [r for r in group if is_clear(got[r["fen"]], r["played"], cfg)]
            same = sum(teaches_the_same(got[r["fen"]], ref[r["fen"]]) for r in kept)
            out[depth] = {
                "roots": len(group),
                "kept": len(kept),
                "teaching_agreement": round(100 * same / len(kept), 1) if kept else None,
            }
        return out

    return {
        "clear": {
            "All levels": clear_rows(roots),
            **{lv: clear_rows([r for r in roots if r["level"] == lv]) for lv in LEVELS},
        },
        "all": rows(roots),
        "levels": by_level,
        "phases": {f"{k[0]} {k[1]}": v for k, v in by_phase.items()},
        "disagreements": differ,
        "left_out": left_out,
        "short": sum(results[d][r["fen"]]["depth"] < d for d in depths if d != reference for r in roots),
    }


def markdown(summary: dict, meta: dict, reference=REFERENCE) -> str:
    def mark(d: int, value) -> str:
        return "" if d == reference else (" ✓" if (value or 0) >= THRESHOLD else " ✗")

    def table(title: str, rows: dict[int, dict]) -> list[str]:
        out = [
            f"**{title}**",
            "",
            "| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |",
            "|---|---|---|---|---|---|---|",
        ]
        for d, r in rows.items():
            t = f"{r['mean_seconds']} s ({r['timed']} timed)" if r["mean_seconds"] is not None else "—"
            out.append(
                f"| {d}{' (reference)' if d == reference else ''} | {r['roots']} "
                f"| {r['root_agreement']} %{mark(d, r['root_agreement'])} "
                f"| {r['teaching_agreement']} %{mark(d, r['teaching_agreement'])} "
                f"| {r['played_nag_agreement']} % | {r['best_nag_agreement']} % | {t} |"
            )
        return out + [""]

    lines = [
        f"# Accuracy budget (#93), {meta['date']} ({meta['revision']})",
        "",
        (
            f"Machine: {meta['machine'].get('cpu', '?')}, {meta['threads']} engine threads, "
            f"{meta['machine'].get('stockfish', '?')}. Card roots of the bench fixtures (#91), graded by the "
            f"project's rules at each depth; depth {reference} is the reference. ✓: at least {THRESHOLD:.0f} % "
            "(the criterion decided in #93)."
        ),
        "",
    ]
    if summary["short"]:
        lines += [
            (
                f"{summary['short']} search(es) below the reference stopped short of their depth (a mate line); they "
                "count, as the product would use them."
            ),
            "",
        ]
    if summary["left_out"]:
        lines += [f"{len(summary['left_out'])} root(s) left out: the reference search stopped short of its depth.", ""]
    lines += [
        f"## Clear puzzles (no other move loses between good_move and {Config().select.clear_gap:g} points)",
        "",
        "As each depth sees them: the cards it would make, and how often they teach what the reference does.",
        "",
        "| Level | " + " | ".join(f"Depth {d}" for d in summary["clear"]["All levels"]) + " |",
        "|---|" + "---|" * len(summary["clear"]["All levels"]),
    ]
    for lv, rows in summary["clear"].items():
        cells = [
            f"{r['kept']}/{r['roots']} kept, {r['teaching_agreement']} %{mark(d, r['teaching_agreement'])}"
            for d, r in rows.items()
        ]
        lines.append(f"| {lv} | " + " | ".join(cells) + " |")
    lines += ["", "## Every card root", ""]
    lines += table("All levels", summary["all"])
    for lv, rows in summary["levels"].items():
        lines += table(lv, rows)
    lines += ["## By phase", ""]
    for k, rows in summary["phases"].items():
        lines += table(k, rows)
    lines += [
        "- **Same accepted set**: the set of accepted moves (!!, □, !?, !) equals the reference's.",
        (
            "- **Same teaching**: the reference's best move is accepted, and no move the reference calls ? or ?? "
            "(a loss over 10 points) is; moves near the good-move threshold may come and go."
        ),
        (
            "- **Played/best move's NAG**: the NAG of the move played in the game, and of the reference's best "
            "move, equals the reference's."
        ),
        "- **Mean time**: of the full search (every legal move), on the roots not already cached.",
        (
            f"- {len(summary['disagreements'])} root/depth pairs disagree; they are listed in the JSON, to examine "
            "with the MCP server's `grade` (#115)."
        ),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("extract")
    ex.add_argument("runs", type=Path, help="a bench run's working folder (its <label>.sqlite caches)")
    rn = sub.add_parser("run")
    rn.add_argument("--stockfish", default="")
    rn.add_argument("--threads", type=int, default=0, help="0 = half the cores")
    rn.add_argument("--workdir", type=Path, default=Path(os.path.expanduser("~/.cache/knightly/accuracy")))
    rn.add_argument("--limit", type=int, default=0, help="only the first N roots of each level (a quick look)")
    rn.add_argument("--busy-ok", action="store_true")
    rn.add_argument("--depths", default="10,13,16,20", help="the depths, comma-separated")
    rn.add_argument("--reference", type=int, default=20, help="the depth the others are compared with")
    args = ap.parse_args()

    if args.cmd == "extract":
        roots = extract(args.runs)
        ROOTS.write_text(json.dumps(roots, indent=1) + "\n", encoding="utf-8")
        print(f"{len(roots)} roots → {ROOTS}")
        return 0

    stockfish = args.stockfish or next((e.path for e in discover()), "")
    if not stockfish:
        print("Stockfish not found; pass --stockfish", file=sys.stderr)
        return 2
    reasons = bench.busy()
    if reasons and not args.busy_ok:
        print("the machine is busy, timings would not compare:", *reasons, sep="\n  ", file=sys.stderr)
        return 3
    depths = tuple(sorted(int(d) for d in args.depths.split(",")))
    reference = args.reference
    if reference not in depths:
        print("--reference must be one of --depths", file=sys.stderr)
        return 2
    roots = json.loads(ROOTS.read_text(encoding="utf-8"))
    if args.limit:
        roots = [r for lv in LEVELS for r in [x for x in roots if x["level"] == lv][: args.limit]]
    args.workdir.mkdir(parents=True, exist_ok=True)
    threads = args.threads or Config().engine.engine_threads()
    results = run(roots, args.workdir, stockfish, threads, lambda m: print(m, file=sys.stderr, flush=True), depths)
    summary = summarise(roots, results, depths, reference)
    meta = {
        "date": datetime.datetime.now(datetime.UTC).date().isoformat(),
        "revision": bench.git_revision(CORE.parent),
        "machine": bench.machine(stockfish, threads),
        "threads": threads,
        "busy": reasons,
        "depths": depths,
        "reference": reference,
        "limit": args.limit or "all",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    stem = (
        "accuracy-budget"
        + (f"-ref{reference}" if reference != REFERENCE else "")
        + (f"-sample{args.limit}" if args.limit else "")
    )
    (OUT / f"{stem}.json").write_text(
        json.dumps({"meta": meta, "summary": summary, "results": {str(d): v for d, v in results.items()}}, indent=1)
        + "\n",
        encoding="utf-8",
    )
    (OUT / f"{stem}.md").write_text(markdown(summary, meta, reference), encoding="utf-8")
    print((OUT / f"{stem}.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
