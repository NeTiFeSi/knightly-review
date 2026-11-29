"""How much a played move must lose to be a candidate, judged against the other moves of its game phase.

A move is a candidate when its loss (points of win rate, 0–100) is above the threshold of its group:
  - the non-mate positions, one group per game phase (opening, middlegame, endgame): `median + k·MAD` of the losses
    in that phase, with the MAD taken raw (not scaled), and never less than the floor (`select.min_loss`);
  - the mate positions (the best line is a forced mate, for either side), one group for all of them, with the same rule.
There is no ceiling: every move above its threshold is a candidate.

The losses are only the ones at or above the floor: moves that can never be a puzzle are not part of the spread.

Pure functions only: the samples come from the cache (`stages/annotate.py`), the rules are here.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable
from dataclasses import dataclass, field

# A group with fewer samples than this has no usable spread: it takes the floor.
MIN_SAMPLES = 10
MATE = "mate"  # the group of the mate positions


@dataclass(frozen=True)
class Thresholds:
    """The threshold of each group, ready to ask with `at`."""

    floor: float
    by_group: dict[str, float] = field(default_factory=dict)  # group (a phase, or MATE) -> threshold

    def to_json(self) -> dict:
        return {"floor": self.floor, "by_group": dict(self.by_group)}

    @classmethod
    def from_json(cls, d: dict) -> Thresholds:
        return cls(floor=d["floor"], by_group=dict(d["by_group"]))

    def at(self, group: str) -> float:
        """The loss a move must pass to be a candidate, in the group of its position (a phase, or MATE)."""
        return self.by_group.get(group, self.floor)


def compute(samples: Iterable[tuple[str, float]], *, k: float, floor: float) -> Thresholds:
    """The thresholds from (group, loss) samples: one per move played, both sides, every game counted."""
    groups: dict[str, list[float]] = {}
    for group, loss in samples:
        groups.setdefault(group, []).append(loss)
    return Thresholds(floor=floor, by_group={g: _cut(xs, k, floor) for g, xs in groups.items()})


def _cut(losses: list[float], k: float, floor: float) -> float:
    """`median + k·MAD` of the losses (raw MAD), never under the floor; the floor alone with too few samples."""
    if len(losses) < MIN_SAMPLES:
        return floor
    m = statistics.median(losses)
    mad = statistics.median(abs(x - m) for x in losses)
    return max(floor, m + k * mad)
