"""Grow an annotated game at one place, as the back of a card asks for it."""

from __future__ import annotations

import io
from collections.abc import Sequence
from contextlib import ExitStack

import chess
import chess.pgn

from . import pgnfiles, ratings, walk
from .engine.search import Searcher
from .options import Options
from .tree import Annotator

ACTIONS = ("move", "stockfish", "maia")


def _ratings(headers: chess.pgn.Headers, source: str) -> dict[chess.Color, int]:
    def one(tag: str, other: str) -> int:
        for value in (headers.get(tag, ""), headers.get(other, "")):
            if value.isdigit() and int(value) > 0:
                return round(ratings.convert(int(value), source, ratings.LICHESS))
        return pgnfiles.DEFAULT_RATING

    return {chess.WHITE: one("WhiteElo", "BlackElo"), chess.BLACK: one("BlackElo", "WhiteElo")}


def grow(game: chess.pgn.Game, path: Sequence[str], action: str, move: str, tree: Annotator) -> list[str]:
    """Do `action` at the node that the UCI moves of `path` lead to. Returns the path of the node to show."""
    node: chess.pgn.GameNode = game
    for uci in path:
        node = node.variation(chess.Move.from_uci(uci))
    if action == "stockfish":
        tree.add_best(node)
    elif action == "maia":
        tree.add_replies(node)
    elif action == "move":
        played = chess.Move.from_uci(move)
        if not node.board().is_legal(played):
            raise ValueError(f"{move} is not legal here")
        return [*path, tree.add_move(node, played).move.uci()]
    else:
        raise ValueError(f"unknown action {action!r}")
    return list(path)


def expand(text: str, source: str, path: Sequence[str], action: str, move: str, opts: Options) -> tuple[str, list[str]]:
    """`grow` on the PGN `text`, with Stockfish and Maia-3 opened for it. Returns the new text and the path to show."""
    game = chess.pgn.read_game(io.StringIO(text))
    if game is None:
        raise ValueError("the PGN could not be read")
    with ExitStack() as stack:
        searchers = []
        for _ in range(opts.engine_threads()):
            engine = walk.open_engine(opts)
            stack.callback(engine.close)
            searchers.append(Searcher(engine, opts.depth))
        maia = walk.open_maia(opts)
        stack.callback(maia.close)
        shown = grow(game, path, action, move, Annotator(searchers, maia, _ratings(game.headers, source)))
    return str(game) + "\n", shown
