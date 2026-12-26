"""Stockfish, asked the two things the annotator needs: a position's best moves, and what one move is worth."""

from __future__ import annotations

import threading
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import chess
import chess.engine

from .. import nags
from ..http import Cancelled
from ..winpct import Eval

LINES = 6  # enough to tell "more than 5 moves hold"; every move is searched when all of these do
SECONDS = 120  # on top of the depth: ends a search that hangs


class EngineError(RuntimeError):
    """Stockfish gave no usable answer."""


@dataclass(frozen=True)
class Position:
    best: Eval
    best_move: chess.Move
    lines: dict[chess.Move, Eval]  # the moves searched, best first; every move left out is worse
    good: tuple[chess.Move, ...]  # the ! moves: within 2 of the best; none when every legal move is
    only: bool  # a single ! move, and every other legal move loses 10 or more


def evals(infos: Iterable[Any]) -> dict[chess.Move, Eval]:
    """The first move of each line of a search, with its evaluation, in the order of `infos`."""
    return {i["pv"][0]: Eval.of(i["score"]) for i in infos if i.get("pv") and "score" in i}


class Searcher:
    def __init__(
        self,
        engine: Any,
        depth: int,
        cancel: threading.Event | None = None,
        resume: threading.Event | None = None,
    ):
        """`engine`: a python-chess `SimpleEngine` (or anything with its `analyse`). While `resume` is given and not
        set, no new search starts."""
        self.engine, self.depth, self.cancel, self.resume = engine, depth, cancel, resume
        self._positions: dict[str, Position] = {}
        self._moves: dict[tuple[str, chess.Move], Eval] = {}

    def _lines(self, board: chess.Board, n: int, root: list[chess.Move] | None = None) -> dict[chess.Move, Eval]:
        while self.resume is not None and not self.resume.wait(0.2):
            if self.cancel is not None and self.cancel.is_set():
                break
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled()
        limit = chess.engine.Limit(depth=self.depth, time=SECONDS)
        infos = self.engine.analyse(board, limit, multipv=n, root_moves=root)
        out = evals(infos)
        if not out:
            raise EngineError(f"Stockfish gave no line for {board.fen()}")
        return out

    def position(self, board: chess.Board) -> Position:
        """`board` must have a legal move."""
        key = board.fen()
        found = self._positions.get(key)
        if found:
            return found
        legal = board.legal_moves.count()
        mover = board.turn

        def holding(lines: dict[chess.Move, Eval]) -> tuple[chess.Move, ...]:
            best = next(iter(lines.values()))
            return tuple(m for m, e in lines.items() if nags.holds(best, e, mover))

        lines = self._lines(board, min(LINES, legal))
        if len(holding(lines)) == len(lines) < legal:
            lines = self._lines(board, legal)
        best_move, best = next(iter(lines.items()))
        good = holding(lines)
        if len(good) == legal:
            good = ()
        only = len(good) == 1 and nags.is_only(best, [e for m, e in lines.items() if m != best_move], mover)
        found = self._positions[key] = Position(best, best_move, lines, good, only)
        return found

    def move(self, board: chess.Board, move: chess.Move) -> Eval:
        """The evaluation of `move` at `board`, comparable with `position(board).best`."""
        known = self.position(board).lines.get(move)
        if known:
            return known
        key = (board.fen(), move)
        if key not in self._moves:
            lines = self._lines(board, 1, [move])
            self._moves[key] = next(iter(lines.values()))
        return self._moves[key]
