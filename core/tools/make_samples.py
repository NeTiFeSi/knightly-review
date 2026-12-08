"""The sample puzzles the add-on offers while a new user waits for their own (#92).

They come from the notes a bench run made (`python -m knightly bench`, #91: anonymised fixtures, a new user's
settings, so play-out cards with no solution trees): a few from each level, spread over the phases, colours and one-
or two-card notes, picked the same way every time. The players' labels become "You" and "Opponent".

    python tools/make_samples.py ~/.cache/knightly/bench/*.sqlite

writes `addon/knightly_review/samples.json`: the notes' PGN, Cards and Notes fields, under keys of their own.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from knightly import puzzles
from knightly.cache import SqliteCache

OUT = Path(__file__).resolve().parents[2] / "addon" / "knightly_review" / "samples.json"
COUNT = 10
PHASES = ("opening", "middlegame", "endgame")


def _tag(p: puzzles.Puzzle, kind: str) -> str:
    return next((t.split("::", 2)[2] for t in p.tags if t.startswith(f"knightly::{kind}::")), "")


def _anonymous(pgn: str, label: str) -> str:
    pgn = pgn.replace(f'"{label}"', '"You"').replace('"opponent"', '"Opponent"')
    return re.sub(r'\[(Site|Link|GameId) "[^"]*"\]\n?', "", pgn)


def _level(label: str) -> tuple[int, str]:
    """`bench-1500` → 1500; a label with no level last."""
    tail = label.rsplit("-", 1)[-1]
    return (int(tail), label) if tail.isdigit() else (10**9, label)


def pick(players: dict[str, list[puzzles.Puzzle]], count: int = COUNT) -> list[tuple[str, puzzles.Puzzle]]:
    """`count` puzzles, a level at a time in turn (lowest first), each time the phase seen least so far, two-card
    notes and the colour seen least first; ties by key, so the same caches give the same samples."""
    chosen: list[tuple[str, puzzles.Puzzle]] = []
    pools = {label: sorted(ps, key=lambda p: p.key) for label, ps in players.items()}
    seen = {"phase": dict.fromkeys(PHASES, 0), "color": {"white": 0, "black": 0}}
    while len(chosen) < count and any(pools.values()):
        for label in sorted(pools, key=_level):
            if len(chosen) >= count or not pools[label]:
                continue

            def rank(p: puzzles.Puzzle) -> tuple:
                return (
                    seen["phase"].get(_tag(p, "phase"), 99),
                    -len(p.card_ids),
                    seen["color"].get(_tag(p, "color"), 99),
                    p.key,
                )

            p = min(pools[label], key=rank)
            pools[label].remove(p)
            chosen.append((label, p))
            seen["phase"][_tag(p, "phase")] = seen["phase"].get(_tag(p, "phase"), 0) + 1
            seen["color"][_tag(p, "color")] = seen["color"].get(_tag(p, "color"), 0) + 1
    return chosen


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("caches", nargs="+", help="a bench run's caches, <label>.sqlite each")
    ap.add_argument("-o", "--out", default=str(OUT))
    ap.add_argument("-n", "--count", type=int, default=COUNT)
    args = ap.parse_args()
    players: dict[str, list[puzzles.Puzzle]] = {}
    for path in args.caches:
        cache = SqliteCache(path)
        try:
            store = puzzles.Store(cache)
            ps = [p for p in (store.get(k) for k in store) if p is not None and p.pgn and "[%krt" in p.pgn]
        finally:
            cache.close()
        players[Path(path).stem] = ps
    notes = [
        {
            "key": f"sample-{i + 1:02d}",
            "pgn": _anonymous(p.pgn, label),
            "cards": p.cards,
            "notes": p.notes,
        }
        for i, (label, p) in enumerate(pick(players, args.count))
    ]
    Path(args.out).write_text(json.dumps(notes, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(notes)} samples → {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
