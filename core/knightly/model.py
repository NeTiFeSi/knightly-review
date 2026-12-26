"""A game, as the sources give it and the cache keeps it."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# "Low on time" before a move: under this many seconds, or under this share of the starting time when that is less
# (6 s in a 1-minute game, 18 s in a 3-minute one, 30 s from 5 minutes on).
LOW_TIME_SECONDS = 30.0
LOW_TIME_SHARE = 0.1


def points(result: str, white: bool = True) -> float | None:
    """What White, or Black, got for a PGN result: 1, 0.5 or 0. None for a game without a result."""
    score = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}.get(result)
    return score if score is None or white else 1 - score


@dataclass
class Game:
    source: str  # "lichess" | "chesscom"
    id: str
    url: str
    white: str
    black: str
    user_is_white: bool
    end_ts: int  # unix seconds
    result: str  # "1-0" | "0-1" | "1/2-1/2" | "*"
    moves: list[str]  # UCI, from the standard start position
    time_class: str = ""
    rated: bool = False
    white_elo: str = ""
    black_elo: str = ""
    event: str = ""
    # The clock: seconds left after each move (as PGN's [%clk]), the starting time and the increment (seconds).
    # Empty when the site or file gave none (games stored before 0.3 got theirs when downloaded again).
    clocks: list[float] = field(default_factory=list)
    clock_start: float = 0.0
    clock_increment: float = 0.0
    start_ts: int = 0  # unix seconds the game began at, when the source says
    termination: str = ""  # how it ended, in the source's words

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"

    def clock_before(self, ply: int) -> float | None:
        """Seconds the player to move had left before the move at `ply` (None: not known)."""
        if ply >= 2:
            return self.clocks[ply - 2] if len(self.clocks) > ply - 2 else None
        return self.clock_start if self.clocks and self.clock_start else None

    def low_on_time(self, ply: int) -> bool | None:
        """Whether the move at `ply` was played low on time (LOW_TIME_SECONDS); None when the clock is unknown,
        and in correspondence games."""
        left = self.clock_before(ply)
        if left is None or self.time_class == "correspondence":
            return None
        limit = min(LOW_TIME_SECONDS, LOW_TIME_SHARE * self.clock_start) if self.clock_start else LOW_TIME_SECONDS
        return left < limit

    def user_result(self) -> float:
        """1 win, 0.5 draw or no result, 0 loss, from the user's side."""
        score = points(self.result, self.user_is_white)
        return 0.5 if score is None else score

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Game:
        d = {k: v for k, v in d.items() if k not in ("site_evals", "start_ply")}  # stored by earlier versions
        return cls(**d)
