"""Trained patterns found again in a new game (#97): the cards of the deck whose position the user reached in the game.

A card is a position (its `fen_key`), with the best move (the answer) and the move the card punished. In a game,
the user's move at such a position is either the answer ("found"), the punished move again ("repeated"), or neither
(not reported). Only a card that had a review before the game ended is credited: a card nobody has reviewed is not
"trained" yet.

Pure: the caller reads the cards and their first review times from the collection.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import chess

from .cache import fen_key
from .model import Game

FOUND = "found"
REPEATED = "repeated"


@dataclass(frozen=True)
class Card:
    key: str  # the note key (puzzle:12:ab12cd34ef56)
    fen_key: str  # the position, as cache.fen_key gives it
    answer: str  # UCI, the best move
    mistake: str  # UCI, the move the card punished
    reviewed_at: float | None  # unix seconds of the first review; None: never reviewed


@dataclass(frozen=True)
class Event:
    kind: str  # FOUND | REPEATED
    key: str  # the card
    ply: int  # the index of the user's move in the game (0 = the first move)
    played: str  # UCI, the user's move


def find(game: Game, cards: Iterable[Card]) -> list[Event]:
    """The trained cards the user met in `game`, in game order. A card counts only if its first review came before
    the game ended (the game's start time is not known, so its end is the best bound: a card first reviewed during
    the game can still count). Several cards may share a position: each is checked. A game with no end time
    (end_ts 0) credits nothing."""
    by_fen: dict[str, list[Card]] = {}
    for c in cards:
        if c.reviewed_at is not None and c.reviewed_at < game.end_ts:
            by_fen.setdefault(c.fen_key, []).append(c)
    if not by_fen:
        return []
    me = chess.WHITE if game.user_is_white else chess.BLACK
    board = chess.Board()
    out: list[Event] = []
    for ply, uci in enumerate(game.moves):
        same = by_fen.get(fen_key(board.fen()), []) if board.turn == me else []
        for card in same:
            if uci == card.answer:
                out.append(Event(FOUND, card.key, ply, uci))
            elif uci == card.mistake:
                out.append(Event(REPEATED, card.key, ply, uci))
        try:
            board.push_uci(uci)
        except ValueError:  # an illegal move: the game does not follow from the start, so nothing after it counts
            break
    return out
