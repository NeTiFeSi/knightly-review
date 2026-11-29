"""How much a played move must lose to be a candidate, judged against the other moves of its ply.

A move is a candidate when its loss (points of win rate, 0–100) passes the threshold of its group:
  - the non-mate positions, one group per ply: `mean + k·std` of the losses at that ply, and never less than
    the floor (`select.min_loss`, a puzzle must lose at least that much); from the median game length on, every
    ply shares one tail group, since few games reach those plies;
  - the mate positions (the best line is a forced mate, for either side), one group for all plies: a mate
    position is judged against the other mate positions, whatever its ply.
A ceiling (`select.blunder_loss`, 0 = off) lets any loss at or above it through, whatever the group's mean.

Pure functions only: the samples come from the cache (`stages/annotate.py`), the rules are here.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass, field

# A group with fewer samples than this has no usable spread: it takes the floor.
MIN_SAMPLES = 10


@dataclass(frozen=True)
class Thresholds:
    """The threshold of each group, ready to ask with `at`."""

    floor: float
    ceiling: float | None  # None: off
    by_ply: dict[int, float] = field(default_factory=dict)  # group key (ply, or `tail_from`) -> threshold
    tail_from: int | None = None  # plies from here on share one group; None: every ply has its own
    mate: float | None = None  # the mate group; None: no mate samples, the floor

    def to_json(self) -> dict:
        return {
            "floor": self.floor,
            "ceiling": self.ceiling,
            "by_ply": {str(k): v for k, v in self.by_ply.items()},
            "tail_from": self.tail_from,
            "mate": self.mate,
        }

    @classmethod
    def from_json(cls, d: dict) -> Thresholds:
        return cls(
            floor=d["floor"],
            ceiling=d["ceiling"],
            by_ply={int(k): v for k, v in d["by_ply"].items()},
            tail_from=d["tail_from"],
            mate=d["mate"],
        )

    def at(self, ply: int, mate: bool = False) -> float:
        """The loss a move played at `ply` must pass to be a candidate. A mate position uses its own group."""
        if mate:
            base = self.floor if self.mate is None else self.mate
        else:
            key = ply if self.tail_from is None or ply < self.tail_from else self.tail_from
            base = self.by_ply.get(key, self.floor)
        return base if self.ceiling is None else min(base, self.ceiling)


def median_length(plies: Iterable[int]) -> int | None:
    """The median game length in plies (half-moves), or None with no games."""
    lengths = [p for p in plies if p > 0]
    if not lengths:
        return None
    return math.ceil(statistics.median(lengths))


def compute(
    samples: Iterable[tuple[int, float, bool]],
    *,
    k: float,
    floor: float,
    ceiling: float = 0.0,
    tail_from: int | None = None,
) -> Thresholds:
    """The thresholds from (ply, loss, is_mate) samples: one per move played, both sides, every game counted.

    `k` is the number of standard deviations above the mean; `ceiling` 0 means off."""
    per_ply: dict[int, list[float]] = {}
    mates: list[float] = []
    for ply, loss, is_mate in samples:
        if is_mate:
            mates.append(loss)
            continue
        key = ply if tail_from is None or ply < tail_from else tail_from
        per_ply.setdefault(key, []).append(loss)
    return Thresholds(
        floor=floor,
        ceiling=ceiling if ceiling > 0 else None,
        by_ply={key: _cut(losses, k, floor) for key, losses in per_ply.items()},
        tail_from=tail_from,
        mate=_cut(mates, k, floor) if len(mates) >= MIN_SAMPLES else None,
    )


def _cut(losses: list[float], k: float, floor: float) -> float:
    """`mean + k·std` of the losses, never under the floor; the floor alone with too few samples."""
    if len(losses) < MIN_SAMPLES:
        return floor
    return max(floor, statistics.fmean(losses) + k * statistics.pstdev(losses))
