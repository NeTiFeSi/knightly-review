"""When a streaming Stockfish search of a game position has seen enough: the annotation's stopping rule.

Annotating a game needs, at each position, the two best lines (MultiPV=2) and the loss of the move played there.
Instead of a fixed depth, the search runs on and is checked at each completed depth (a *checkpoint*: every line
reported at the same depth, none of them a bound). It stops at the first checkpoint where:

- line 1 has a mate score (either side): a forced mate is judged by whether a move keeps it, not by its length; or
- the depth is at least `D_MIN`, the *decision* is the same as at the depth before, and the best line's expected
  score moved by at most `DELTA` points. The decision is what the grades depend on: the best move, whether line
  2 is a good move too (within `good_move`, or also a mate), whether line 1 mates, and the loss class of each
  move of interest that is one of the lines (how many of the grade thresholds its loss is past); or
- the search has used `N_MAX` nodes: it stops there, *capped*, and keeps what it has.

Calibrated on 801 positions of real games against 32M-node searches: the grades agree 92 % of the time (two
identical searches agree 91–94 %, Stockfish's threads are not deterministic), at 170k nodes a position on average;
a fixed depth 10 agreed 91 % at 228k. A search over chosen root moves only (`searchmoves`) uses the same rule, its
decision being the loss class of each of those moves against a given best score.

Bump `VERSION` when the rule or its constants change: annotations made under another version are made again.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..model import Line

VERSION = 1
D_MIN = 6  # no stop for stability before this depth (shallower decisions look stable but often aren't)
DELTA = 3.0  # the best line may move this much (expected-score points) between the two depths
N_MAX = 4_000_000  # nodes after which the search stops anyway (capped)
EXTEND = 2  # extra depths when a loss measured across two searches sits within DELTA of a threshold


def win_pct(line: Line, white: bool) -> float:
    return line.score.win_pct(white)


def loss_class(loss: float, thresholds: list[float]) -> int:
    """How many of the grade thresholds `loss` is past."""
    return sum(loss > t + 1e-9 for t in thresholds)


def near_threshold(loss: float, thresholds: list[float]) -> bool:
    return any(abs(loss - t) <= DELTA for t in thresholds)


@dataclass
class Checkpoint:
    depth: int
    nodes: int
    lines: list[Line]  # best first


@dataclass
class Stopper:
    """Decides, checkpoint by checkpoint, when to stop.

    `white`: the side to move is White. `good_move` and `thresholds` are the grading settings. `moves`: the moves
    whose loss class matters (the moves played there). `best`: for a search over chosen root moves, the best
    line of the position (from its MultiPV=2 search); the decision is then each line's loss class against it."""

    white: bool
    good_move: float
    thresholds: list[float]
    moves: set[str] = field(default_factory=set)
    best: Line | None = None
    last: tuple | None = None
    last_e: float | None = None
    why: str = ""

    def decision(self, cp: Checkpoint) -> tuple:
        lines = cp.lines
        if self.best is not None:
            top = win_pct(self.best, self.white)
            return tuple(
                sorted((l.moves[0], loss_class(max(0.0, top - win_pct(l, self.white)), self.thresholds)) for l in lines)
            )
        a = lines[0]
        b = lines[1] if len(lines) > 1 else None
        ea = win_pct(a, self.white)
        second = None
        if b is not None:
            eb = win_pct(b, self.white)
            second = (
                b.score.mate is not None and (b.score.mate > 0) == self.white,
                ea - eb <= self.good_move,
                loss_class(max(0.0, ea - eb), self.thresholds) if b.moves and b.moves[0] in self.moves else None,
            )
        return (a.moves[0] if a.moves else None, a.score.mate is not None, second)

    def done(self, cp: Checkpoint) -> bool:
        """Whether the search can stop at this checkpoint (`why` says why: 'mate', 'stable' or 'capped')."""
        if cp.nodes >= N_MAX:
            self.why = "capped"
            return True
        if self.best is None and cp.lines[0].score.mate is not None:
            self.why = "mate"
            return True
        dec = self.decision(cp)
        e = win_pct(cp.lines[0], self.white)
        stable = cp.depth >= D_MIN and dec == self.last and self.last_e is not None and abs(e - self.last_e) <= DELTA
        self.last, self.last_e = dec, e
        if stable:
            self.why = "stable"
        return stable


@dataclass
class Until:
    """Stops at the first checkpoint at `depth` or deeper (or capped): a search taken further on purpose."""

    depth: int
    why: str = ""

    def done(self, cp: Checkpoint) -> bool:
        if cp.nodes >= N_MAX or cp.depth >= self.depth:
            self.why = "capped" if cp.depth < self.depth else "deepened"
            return True
        return False


def thresholds(cfg) -> list[float]:
    """The losses where a grade changes: a good move, an inaccuracy, a mistake, a blunder, and a puzzle."""
    a = cfg.annotate
    return sorted({a.good_move, a.inaccuracy, 10.0, 20.0, cfg.select.min_loss_at(0)})
