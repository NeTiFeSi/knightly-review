"""Opening theory: the positions of Lichess's opening table, and the names of those that have one.

`openings.tsv` is made from https://github.com/lichess-org/chess-openings (CC0) at commit 48a8c0e: one line per
position reached by any of its lines, as EPD, a tab, and the opening's name (empty for a position on the way to one).
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache
from pathlib import Path

import chess

LONGEST = 40  # no line of the table is longer, in plies


@cache
def _table() -> dict[str, str]:
    text = (Path(__file__).parent / "openings.tsv").read_text(encoding="utf-8")
    return dict(line.split("\t") for line in text.splitlines())


def find(board: chess.Board, moves: Iterable[chess.Move]) -> tuple[int, str]:
    """For the game of `moves` from `board`: the plies up to its last book move (the last one that reaches a position
    of the table, by any move order), and the name of the opening (empty when there is none)."""
    table = _table()
    b = board.copy(stack=False)
    plies, name = 0, ""
    for ply, move in enumerate(moves, start=1):
        if ply > LONGEST:
            break
        b.push(move)
        found = table.get(b.epd())
        if found is not None:
            plies = ply
            name = found or name
    return plies, name
