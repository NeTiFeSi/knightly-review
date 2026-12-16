"""Data shared by the stages. Everything is JSON-friendly so it can cross a process boundary."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# "Low on time" before a move: under this many seconds, or under this share of the starting time when that is less
# (6 s in a 1-minute game, 18 s in a 3-minute one, 30 s from 5 minutes on).
LOW_TIME_SECONDS = 30.0
LOW_TIME_SHARE = 0.1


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
    # For a game played out from a position of another one: the plies before that position, which are not of this game.
    start_ply: int = 0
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
        """1 win, 0.5 draw, 0 loss, from the user's side."""
        if self.result == "1/2-1/2":
            return 0.5
        if self.result in ("1-0", "0-1"):
            return 1.0 if (self.result == "1-0") == self.user_is_white else 0.0
        return 0.5

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Game:
        d = {k: v for k, v in d.items() if k != "site_evals"}  # older caches stored Lichess's evals
        return cls(**d)


class NoWdl(ValueError):
    """A score without the engine's win/draw/loss numbers (the engine must support UCI_ShowWDL)."""


@dataclass(frozen=True)
class Score:
    """Engine score from White's point of view.

    `cp`/`mate` are for display (`[%eval]`). `wdl` is the engine's own win/draw/loss
    estimate in per mille, White's view; all judgements use it.
    """

    cp: int | None = None
    mate: int | None = None
    wdl: tuple[int, int, int] | None = None

    def win_pct(self, white: bool = True) -> float:
        """Expected score 0..100 for the given side: (wins + draws / 2), from the engine's WDL."""
        if self.wdl is None:
            raise NoWdl("score has no WDL")
        w, d, l = self.wdl
        total = (w + d + l) or 1
        own, _other = (w, l) if white else (l, w)
        return 100 * (own + d / 2) / total

    def pgn(self) -> str:
        """Value for a `[%eval …]` comment."""
        if self.mate is not None:
            return f"#{self.mate}"
        return f"{(self.cp or 0) / 100:.2f}"

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"cp": self.cp} if self.mate is None else {"mate": self.mate}
        if self.wdl is not None:
            d["wdl"] = list(self.wdl)
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Score:
        wdl = d.get("wdl")
        return cls(cp=d.get("cp"), mate=d.get("mate"), wdl=tuple(wdl) if wdl else None)


@dataclass
class Line:
    score: Score
    moves: list[str]  # UCI principal variation
    depth: int | None = None  # the depth the line was searched to, when known (the `[%eval x,depth]` of a PGN)

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"score": self.score.to_json(), "moves": self.moves}
        if self.depth is not None:
            d["depth"] = self.depth
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Line:
        return cls(Score.from_json(d["score"]), list(d["moves"]), d.get("depth"))


@dataclass
class Eval:
    depth: int
    lines: list[Line]  # best first
    source: str = "engine"

    @property
    def score(self) -> Score:
        return self.lines[0].score

    def to_json(self) -> dict[str, Any]:
        return {
            "depth": self.depth,
            "source": self.source,
            "lines": [l.to_json() for l in self.lines],
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Eval:
        return cls(
            depth=d["depth"],
            source=d.get("source", "engine"),
            lines=[Line.from_json(l) for l in d["lines"]],
        )


@dataclass
class Choice:
    """One candidate move shown on the back of a card."""

    move: str  # UCI
    nag: int
    score: Score  # after the move (White's view)
    children: list[Choice] = field(default_factory=list)  # what follows the move, best first (the solution tree)
    comment: str = ""  # shown with the move (why the line ends here…)
    tag: int = 0  # cloze number of the puzzle whose answer this move is (written as [%kr N])
    why: str = ""  # the explanation, facts of the lines (written as [%why ...], see explain.py)
    pv: tuple[str, ...] = ()  # the principal variation of the line, UCI (what its explanation reads)


@dataclass
class CardSpec:
    fen_key: str
    ply: int
    played: Choice
    alternatives: list[Choice]  # best first, without the played move
    loss: float
    comment: str = ""
    mine: bool = True
    motifs: list[str] = field(default_factory=list)  # tactical motifs of the best move, main one first
    mate: bool = False  # the best move mates by force (the tree follows mates to the end, see follow.py)
    target: int | None = (
        None  # the play-out's moves (target.py, written as [%krt N]; 0: the card's setting); None: not sought
    )


@dataclass
class NoteSpec:
    """What the add-on writes into the collection. `key` finds the note again."""

    key: str
    pgn: str
    cards: str
    notes: str
    tags: list[str]
    card_ids: dict[str, int]  # fen_key -> cloze number
    new_cards: int = 0
    retag: bool = True  # replace the note's generated tags with `tags` (False: a note in the collection keeps its own)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)
