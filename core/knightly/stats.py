"""Your moves against your opponents', over all your annotated games: accuracy, precision and three recalls, by phase,
colour, piece and square.

- accuracy: Lichess's, of the moves' losses.
- precision: the share of the moves that are not ?!, ? or ??.
- recall: of the positions with a ! move, the share where one was played; over all of them (`all`), over those with
  one or two ! moves (`critical`) and over those right after a ? or ?? (`punish`). By piece and by square, a ! move
  counts for the move played and a miss for Stockfish's best move.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any

import chess
import chess.pgn

from . import moveinfo, nags, pgnfiles, summary

log = logging.getLogger(__name__)

SIDES = ("you", "them")
RECALLS = ("punish", "critical", "all")
CRITICAL = 2  # ! moves, at most, in a critical position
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
        self.clean = self.moves = 0
        self.recall = {r: [0, 0] for r in RECALLS}  # found, positions

    def result(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.moves:
            out["accuracy"] = [summary.accuracy(self.losses), self.moves]
            out["precision"] = [round(100 * self.clean / self.moves), self.moves]
        for name, (found, total) in self.recall.items():
            if total:
                out[name] = [round(100 * found / total), total]
        return out


class Stats:
    def __init__(self) -> None:
        self.games = 0
        self._buckets: dict[str, dict[str, _Bucket]] = {s: {} for s in SIDES}

    def _at(self, side: str, key: str) -> _Bucket:
        return self._buckets[side].setdefault(key, _Bucket())

    def add(self, game: chess.pgn.Game, mine: chess.Color) -> None:
        self.games += 1
        book = summary.book_plies(game)
        for node in game.mainline():
            info = moveinfo.read(node.comment)
            marks = node.nags
            if "loss" not in info:
                continue
            board = node.parent.board()
            side = SIDES[board.turn != mine]
            keys = _keys(board, node.move, summary._phase(node, book))
            clean = not marks & nags.BAD
            for key in keys:
                b = self._at(side, key)
                b.losses.append(info["loss"])
                b.moves += 1
                b.clean += clean
            found = moveinfo.read_best(node.comment)
            if found is None or not found[1] or not board.is_legal(found[0]):
                continue
            best, good = found
            hit = clean and info["loss"] <= nags.HOLDS
            kinds = ["all"]
            if good <= CRITICAL:
                kinds.append("critical")
            previous = node.parent
            if isinstance(previous, chess.pgn.ChildNode) and previous.nags & {nags.MISTAKE, nags.BLUNDER}:
                kinds.append("punish")
            for key in keys if hit else _keys(board, best, summary._phase(node, book)):
                b = self._at(side, key)
                for kind in kinds:
                    b.recall[kind][0] += hit
                    b.recall[kind][1] += 1

    def result(self) -> dict[str, Any]:
        """`{"games": n, "you": {key: {measure: [percent, out of how many]}}, "them": {…}}`."""
        sides = {s: {k: b.result() for k, b in found.items()} for s, found in self._buckets.items()}
        return {"games": self.games, **sides}


class _Mainline(chess.pgn.GameBuilder):
    """Reads a game without its variations."""

    def begin_variation(self) -> chess.pgn.SkipType:
        return chess.pgn.SKIP


def _games(paths: Iterable[Path]) -> Iterator[chess.pgn.Game]:
    for path in paths:
        try:
            game = chess.pgn.read_game(io.StringIO(path.read_text(encoding="utf-8-sig")), Visitor=_Mainline)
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
