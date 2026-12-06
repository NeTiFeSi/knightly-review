"""Stage 3, select: which moves of your games are puzzle candidates.

Input: a game annotated completely (stage 2) and what is on cards already (`Ledger`). Output: the moves of that game
that lose more than half of `select.min_loss` (the annotation is shallow: it only rules out the clearly fine moves). Positions on cards already, or merged into a
similar puzzle, are never offered again. How many of them become puzzles (the per-game quotas) is the build's call.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from ..config import Config, Select
from ..puzzles import Puzzle, puzzle_id
from .annotate import Unit


@dataclass
class Ledger:
    """What the collection holds, shared by the stages: written by the builder as it makes notes, read by
    the selector so nothing is offered twice."""

    known: dict[str, Puzzle] = field(default_factory=dict)  # puzzle id → puzzle, of the notes made so far
    merged: set[str] = field(default_factory=set)  # puzzle ids merged into a similar puzzle's note
    claimed: set[str] = field(default_factory=set)  # fen keys of every card's position: never made twice

    @classmethod
    def of(cls, known: list[Puzzle], claimed: set[str]) -> Ledger:
        return cls(
            known={p.id: p for p in known},
            merged={bid for p in known for bid in p.links},
            claimed=set(claimed),
        )


class Selector:
    def __init__(self, cfg: Config, ledger: Ledger):
        self.cfg, self.ledger = cfg, ledger

    def open(self, units: list[Unit], ply: int) -> list[Unit]:
        """The positions not on a card yet, nor merged into a similar puzzle: the ones worth annotating."""
        led = self.ledger
        out = []
        for u in units:
            if u.pos.key in led.claimed:
                continue
            pid = puzzle_id(u.pos.fen, ply)
            if pid in led.known or pid in led.merged:
                continue
            out.append(u)
        return out

    def passes(self, loss: float) -> bool:
        """Whether a move that lost `loss` (by the annotation) is a candidate. The annotation is shallow: it only
        rules out the clearly fine moves, so it asks half of `min_loss`; the build's full search decides."""
        return loss > self.cfg.select.min_loss / 2


@dataclass
class Quota:
    """How many more puzzles one game may get (`select.max_puzzles_per_game`, and per game phase), from the puzzles
    it has (`made`: phase → count). The candidates come biggest loss first: a phase that has its puzzles lets a
    smaller mistake of another phase in, until the game has all of its puzzles."""

    sel: Select
    made: Counter[str] = field(default_factory=Counter)

    def full(self) -> bool:
        return 0 <= self.sel.max_puzzles_per_game <= self.made.total()

    def allows(self, phase: str) -> bool:
        return not self.full() and not 0 <= self.sel.phase_limit(phase) <= self.made[phase]
