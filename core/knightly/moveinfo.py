"""What the card shows on a move's arrow, kept in the move's comment as `[%kr sf=2 loss=3.4 maia=1 p=0.42 wdl=0.55]`:
Stockfish's rank and the expected score lost, Maia-3's rank and probability, and Maia-3's expected score for White in
the position after the move. A ! move beside a mistake of yours also has `from`, the rating from which Maia-3 expects it
(see reach.py), and such a mistake `gap`, how many Lichess points above yours a good move is expected. Every part is optional."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import chess

from . import nags
from .winpct import Eval, of_game_over

_COMMAND = re.compile(r"\s*\[%kr[^\]]*\]")
_COMMANDS = re.compile(r"\[%[^\]]*\]")
_HELD = re.compile(r"\s*\[%held \d+\]")
_END = "[%end]"
AFTER = "After the game:"  # begins the summary on a game's last move (see summary.py)
_BEST = re.compile(r"\[%best ([01]) (\d+) (-|[a-h1-8qrbn,]+)\]")


@dataclass(frozen=True)
class Best:
    """What the statistics need of the position a move of the game was played in."""

    good: tuple[chess.Move, ...]  # its ! moves, Stockfish's best first; none when every move holds
    only: bool  # a single move held
    rare: int  # how many of the ! moves Maia-3 gives under 10 % at the mover's rating


def best(good: Sequence[chess.Move], only: bool, rare: int) -> str:
    moves = ",".join(m.uci() for m in good) or "-"
    return f"[%best {int(only)} {rare} {moves}]"


def read_best(comment: str) -> Best | None:
    m = _BEST.search(comment)
    if not m:
        return None
    moves = () if m[3] == "-" else tuple(chess.Move.from_uci(u) for u in m[3].split(","))
    return Best(moves, m[1] == "1", int(m[2]))


def now_holds(comment: str, move: chess.Move, nag: int, p: float) -> str:
    """`comment`, of a mistake that a deeper search found to hold, with `move` among the position's ! moves: `nag` is
    its new mark, `p` Maia-3's probability for it."""
    found = read_best(comment)
    if found is None:
        return comment
    rare = int(p < nags.RARE)
    if not nag:  # every move holds
        new = best((), False, 0)
    elif nag in (nags.ONLY, nags.BRILLIANT):
        new = best((move,), True, rare)
    elif move in found.good:
        new = best(found.good, False, found.rare)
    else:
        new = best((*found.good, move), False, found.rare + rare)
    return _BEST.sub(new, comment)


def put_held(comment: str, depth: int) -> str:
    """Note that the move was marked as a mistake until a search to `depth` found that it holds."""
    return f"{_HELD.sub('', comment)} [%held {depth}]".strip()


def is_held(comment: str) -> bool:
    return _HELD.search(comment) is not None


def put_end(comment: str) -> str:
    """Note that the move was the game's last, before moves are added after it."""
    return comment if _END in comment else f"{comment} {_END}".strip()


def played(comments: Sequence[str]) -> int:
    """How many moves of a main line were played, from the comments of all of them: moves added after a game's last one
    follow it in the file. The last one has our note, or the game's summary. In a file from before those it is the last
    with a clock, if all up to it have one; without clocks nothing tells, and all count as played. The card has the
    same rule (`parseGame` in card/src/moves.ts)."""
    for mark in (_END, AFTER):
        found = [i for i, c in enumerate(comments, start=1) if mark in c]
        if found:
            return found[-1]
    clocked = [i for i, c in enumerate(comments, start=1) if "[%clk" in c]
    return len(clocked) if clocked and clocked[-1] == len(clocked) else len(comments)


def of_move(
    move: chess.Move,
    after: chess.Board,
    best: Eval,
    ev: Eval,
    lines: Sequence[chess.Move],
    policy: Sequence[tuple[chess.Move, float]],
    maia: Any,
    ratings: dict[chess.Color, int],
) -> dict[str, float]:
    """`lines`: the moves Stockfish searched at the position, best first. `policy`: Maia-3's there."""
    out: dict[str, float] = {"loss": round(nags.loss(best, ev, not after.turn), 1)}
    if move in lines:
        out["sf"] = list(lines).index(move) + 1
    for rank, (m, p) in enumerate(policy, start=1):
        if m == move:
            out["maia"], out["p"] = rank, round(p, 3)
            break
    wdl = outcome(after, maia, ratings)
    if wdl is not None:
        out["wdl"] = wdl
    return out


def outcome(board: chess.Board, maia: Any, ratings: dict[chess.Color, int]) -> float | None:
    if board.is_game_over():
        return round(of_game_over(board).win(chess.WHITE) / 100, 2)
    ask = getattr(maia, "outcome", None)
    if ask is None:
        return None
    return round(ask(board, ratings[board.turn], ratings[not board.turn]), 2)


def command(info: dict[str, float]) -> str:
    return "[%kr " + " ".join(f"{k}={v:g}" for k, v in info.items()) + "]"


def put(comment: str, info: dict[str, float]) -> str:
    rest = _COMMAND.sub("", comment).strip()
    return f"{rest} {command(info)}".strip()


def read(comment: str) -> dict[str, float]:
    found = _COMMAND.search(comment)
    pairs = re.findall(r"(\w+)=([\d.eE+-]+)", found[0]) if found else []
    return {k: float(v) for k, v in pairs}


def words(comment: str) -> str:
    return " ".join(_COMMANDS.sub(" ", comment).split())


def with_text(comment: str, text: str) -> str:
    """`comment` with its words replaced by `text` and its commands kept."""
    text = text.replace("{", "(").replace("}", ")").replace("[%", "[")
    return " ".join([t for t in [text.strip()] if t] + _COMMANDS.findall(comment))
