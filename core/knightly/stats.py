"""Your moves against your opponents', over all your annotated games, in total and by phase, colour, piece and square.

- accuracy: Lichess's, of the moves' losses. precision: the share of the moves that are not ?!, ? or ??.
- recall: of the positions with a ! move, the share where one was played; over all of them (`all`), over those with
  one or two ! moves (`critical`) and over those right after a ? or ?? (`punish`).
- `good`, `only`, `brilliant`: how many of the positions that offered a !!/□/!/!? move, a single move, or a single move
  Maia-3 gives under 10 %, were met with it. `creative`: of the positions with a ! move Maia-3 gives under 10 % at the
  mover's rating, the share where such a move was played.
- `dubious`, `mistake`, `blunder`, `errors`: the share of the moves marked so.
- time, by the clocks; `conversion` and `resilience`: of the games where a side was winning (80 %) or losing (20 %),
  those it won or did not lose.

By piece and by square, a move found counts for the move played and a miss for Stockfish's best move.
"""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any

import chess
import chess.pgn

from . import moveinfo, nags, pgnfiles, summary

log = logging.getLogger(__name__)

SIDES = ("you", "them")
GOOD_MARKS = frozenset({nags.GOOD, nags.BRILLIANT, nags.ONLY, nags.INTERESTING})
ERRORS = {nags.DUBIOUS: "dubious", nags.MISTAKE: "mistake", nags.BLUNDER: "blunder"}
CRITICAL = 2  # ! moves, at most, in a critical position
WINNING = 80.0
FAST = 5.0  # seconds
TROUBLE = 0.10  # of the starting clock
PIECES = {
    chess.PAWN: "pawn",
    chess.KNIGHT: "knight",
    chess.ROOK: "rook",
    chess.QUEEN: "queen",
    chess.KING: "king",
}


def piece(board: chess.Board, move: chess.Move) -> str:
    kind = board.piece_type_at(move.from_square)
    if kind == chess.BISHOP:
        light = chess.BB_SQUARES[move.from_square] & chess.BB_LIGHT_SQUARES
        return "bishop_light" if light else "bishop_dark"
    return PIECES[kind]


def _keys(board: chess.Board, move: chess.Move, phase: str) -> tuple[str, ...]:
    color = "white" if board.turn else "black"
    return (
        "all",
        f"phase:{phase}",
        f"color:{color}",
        f"piece:{piece(board, move)}",
        f"from:{color}:{chess.square_name(move.from_square)}",
        f"to:{color}:{chess.square_name(move.to_square)}",
    )


class _Bucket:
    def __init__(self) -> None:
        self.losses: list[float] = []
        self.shares: dict[str, list[int]] = {}  # measure: [so many, out of]
        self.times: dict[str, list[float]] = {}  # measure: [seconds, moves]

    def count(self, measure: str, hit: bool) -> None:
        share = self.shares.setdefault(measure, [0, 0])
        share[0] += hit
        share[1] += 1

    def time(self, measure: str, seconds: float) -> None:
        t = self.times.setdefault(measure, [0.0, 0])
        t[0] += seconds
        t[1] += 1

    def result(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.losses:
            out["accuracy"] = [summary.accuracy(self.losses), len(self.losses)]
        for name, (hits, total) in self.shares.items():
            out[name] = [round(100 * hits / total), hits, total]
        for name, (seconds, moves) in self.times.items():
            out[name] = [round(seconds / moves, 1), int(moves)]
        return out


def _control(game: chess.pgn.Game) -> tuple[float, float] | None:
    m = re.fullmatch(r"(\d+)(?:\+(\d+))?", game.headers.get("TimeControl", ""))
    return (float(m[1]), float(m[2] or 0)) if m else None


def _clock(node: chess.pgn.ChildNode, control: tuple[float, float] | None) -> tuple[float, float] | None:
    """Seconds spent on the move and seconds there were for it, when the clocks say."""
    left = node.clock()
    if left is None or control is None:
        return None
    previous = node.parent.parent if isinstance(node.parent, chess.pgn.ChildNode) else None
    if isinstance(previous, chess.pgn.ChildNode):
        had, increment = previous.clock(), control[1]
    else:
        had, increment = control[0], 0.0
    if had is None:
        return None
    return max(0.0, had - left + increment), had


class Stats:
    def __init__(self) -> None:
        self.games = 0
        self._buckets: dict[str, dict[str, _Bucket]] = {s: {} for s in SIDES}

    def _at(self, side: str, key: str) -> _Bucket:
        return self._buckets[side].setdefault(key, _Bucket())

    def add(self, game: chess.pgn.Game, mine: chess.Color) -> None:
        self.games += 1
        book = summary.book_plies(game)
        control = _control(game)
        high, low = 0.0, 100.0  # White's best and worst expected score
        for node in game.mainline():
            white = summary._white_win(node)
            if white is not None:
                high, low = max(high, white), min(low, white)
            self._move(node, mine, book, control)
        points = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}.get(game.headers.get("Result", "*"))
        if points is None:
            return
        for color in chess.COLORS:
            bucket = self._at(SIDES[color != mine], "all")
            score = points if color else 1 - points
            best, worst = (high, low) if color else (100 - low, 100 - high)
            if best >= WINNING:
                bucket.count("conversion", score == 1)
            if worst <= 100 - WINNING:
                bucket.count("resilience", score > 0)

    def _move(self, node: chess.pgn.ChildNode, mine: chess.Color, book: int, control: tuple[float, float] | None):
        info = moveinfo.read(node.comment)
        if "loss" not in info:
            return
        board = node.parent.board()
        side = SIDES[board.turn != mine]
        phase = summary._phase(node, book)
        keys = _keys(board, node.move, phase)
        marks = node.nags
        clean = not marks & nags.BAD
        clock = _clock(node, control)
        for key in keys:
            b = self._at(side, key)
            b.losses.append(info["loss"])
            b.count("precision", clean)
            b.count("errors", not clean)
            for nag, name in ERRORS.items():
                b.count(name, nag in marks)
            if clock:
                b.time("time", clock[0])
                b.time("time_bad" if not clean else "time_fine", clock[0])
                if not clean:
                    b.count("fast_errors", clock[0] < FAST)
                    b.count("trouble_errors", clock[1] < TROUBLE * control[0])
        found = moveinfo.read_best(node.comment)
        if found is None or not board.is_legal(found.move):
            return
        marked_good = bool(marks & GOOD_MARKS)
        if not found.good and not marked_good:
            return
        hit = found.good > 0 and clean and info["loss"] <= nags.HOLDS
        results = {}
        if found.good:
            results["all"] = hit
            if found.good <= CRITICAL:
                results["critical"] = hit
            previous = node.parent
            if isinstance(previous, chess.pgn.ChildNode) and previous.nags & {nags.MISTAKE, nags.BLUNDER}:
                results["punish"] = hit
            if found.only:
                results["only"] = hit
                if found.rare:
                    results["brilliant"] = hit
            if found.rare:
                results["creative"] = hit and info.get("p", 0.0) < nags.RARE
        best_keys = _keys(board, found.move, phase)
        for measure, won in [*results.items(), ("good", marked_good)]:
            for key in keys if won else best_keys:
                self._at(side, key).count(measure, won)

    def result(self) -> dict[str, Any]:
        """`{"games": n, "you": {key: {measure: [...]}}, "them": {…}}`. A share is `[percent, so many, out of]`;
        accuracy is `[value, moves]` and a time `[seconds per move, moves]`."""
        sides = {s: {k: b.result() for k, b in found.items()} for s, found in self._buckets.items()}
        return {"games": self.games, **sides}


def _games(paths: Iterable[Path]) -> Iterator[chess.pgn.Game]:
    for path in paths:
        try:
            game = chess.pgn.read_game(io.StringIO(path.read_text(encoding="utf-8-sig")))
        except (OSError, UnicodeDecodeError, ValueError):
            log.exception("could not read %s", path)
            continue
        if game is not None:
            yield game


def of_folder(folder: Path, names: Sequence[str]) -> dict[str, Any]:
    """The statistics of the annotated games in `folder` that one of `names` played."""
    lower = {n.lower() for n in names}
    stats = Stats()
    for game in _games(pgnfiles.existing(folder).values()):
        white = game.headers.get("White", "").lower() in lower
        black = game.headers.get("Black", "").lower() in lower
        if white != black:
            stats.add(game, chess.WHITE if white else chess.BLACK)
    return stats.result()
