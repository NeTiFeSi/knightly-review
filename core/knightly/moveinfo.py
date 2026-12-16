"""What the card shows on a move's arrow, kept in the move's comment as `[%kr sf=2 loss=3.4 maia=1 p=0.42 wdl=0.55]`:
Stockfish's rank and the expected score lost, Maia-3's rank and probability, and Maia-3's expected score for White in
the position after the move. Every part is optional."""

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
_BEST = re.compile(r"\[%best ([a-h1-8qrbn]+) (\d+)(?: ([01]) (\d+))?\]")


@dataclass(frozen=True)
class Best:
    """What the statistics need of the position a move of the game was played in."""

    move: chess.Move  # Stockfish's best
    good: int  # how many ! moves there were
    only: bool | None = None  # a single move held; None: the game was annotated before this was recorded
    rare: int | None = None  # how many of the ! moves Maia-3 gives under 10 % at the mover's rating


def best(move: chess.Move, good: int, only: bool, rare: int) -> str:
    return f"[%best {move.uci()} {good} {int(only)} {rare}]"


def read_best(comment: str) -> Best | None:
    m = _BEST.search(comment)
    if not m:
        return None
    move = chess.Move.from_uci(m[1])
    return Best(move, int(m[2])) if m[3] is None else Best(move, int(m[2]), m[3] == "1", int(m[4]))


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
