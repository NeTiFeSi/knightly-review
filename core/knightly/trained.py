"""Trained patterns found again in a new game (#97): the cards of the deck whose position the user reached in the game.

A card is a position (its `fen_key`), with the best move (the answer) and the move the card punished. In a game,
the user's move at such a position is either the answer ("found"), the punished move again ("repeated"), or neither
(not reported). Only a card that had a review before the game ended is credited: a card nobody has reviewed is not
"trained" yet.

Pure: the caller reads the cards and their first review times from the collection.
"""

from __future__ import annotations

import io
import time
from collections.abc import Iterable
from dataclasses import dataclass

import chess
import chess.pgn

from .cache import Cache, fen_key
from .model import Game
from .notes import KR_TAG

FOUND = "found"
REPEATED = "repeated"
SOURCES = ("lichess", "chesscom", "pgn")
CHECKED_KEY = "trained_checked"  # kv: the keys (Game.key) of the games already checked
LOG_KEY = "trained_log"  # kv: [game end time, card key, FOUND | REPEATED] for every event (the statistics read it)
LOG_MAX = 5000  # the newest events kept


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


def cards_of_note(key: str, pgn: str, first_review: dict[int, float]) -> list[Card]:
    """The cards of a puzzle note (its PGN, see notes.py): each mainline `[%kr N]` move is punished (moves inside
    variations are not cards), and the answer is the alternative of the same position tagged `[%kr N]` too (else
    the first untagged alternative). A position with no answer gives no card. `first_review`: cloze number → unix time of that card's first review (a card never reviewed is
    absent)."""
    out: list[Card] = []
    f = io.StringIO(pgn)
    while (g := chess.pgn.read_game(f)) is not None:
        for node in g.mainline():
            m = KR_TAG.search(node.comment or "")
            if m is None or node.parent is None or node.move is None:
                continue
            parent = node.parent
            alts = [v for v in parent.variations if v is not node and v.move is not None]
            tagged = [v for v in alts if (t := KR_TAG.search(v.comment or "")) and t.group(1) == m.group(1)]
            untagged = [v for v in alts if KR_TAG.search(v.comment or "") is None]  # not another card's answer
            answer = (tagged or untagged or [None])[0]
            if answer is None:
                continue
            out.append(
                Card(
                    key=key,
                    fen_key=fen_key(parent.board().fen()),
                    answer=answer.move.uci(),
                    mistake=node.move.uci(),
                    reviewed_at=first_review.get(int(m.group(1))),
                )
            )
    return out


def new_games(cache: Cache) -> list[Game]:
    """The games not checked yet (every source; a game is checked once, by its key, so an older game that arrives
    later is still checked). The first time (no record yet), the games already in the cache are the history: they
    are marked checked, not reported, so an update does not tag the whole past at once."""
    if cache.get(CHECKED_KEY) is None:
        mark_checked(cache, [g for src in SOURCES for g in cache.games_from(src)])
        return []
    done = set(cache.get(CHECKED_KEY, []))
    return [g for src in SOURCES for g in cache.games_from(src) if g.key not in done]


def line(end_ts: float, kind: str) -> str:
    """The sentence the card's back shows for one event, dated by the game (`Came up again on 12 Dec 2026: …`)."""
    day = time.strftime("%d %b %Y", time.localtime(end_ts)) if end_ts else "an earlier game"
    what = "you found it" if kind == FOUND else "you played the mistake again"
    return f"Came up again on {day}: {what}."


def record(cache: Cache, checked: Iterable[tuple[Game, list[Event]]]) -> None:
    """Keep the events of the checked games (for the statistics). Call with `mark_checked` once they are acted on."""
    log = list(cache.get(LOG_KEY, []))
    log += [[g.end_ts, e.key, e.kind] for g, events in checked for e in events]
    cache.set(LOG_KEY, log[-LOG_MAX:])


def mark_checked(cache: Cache, games: Iterable[Game]) -> None:
    """Call after the games' events are acted on (tagged): a failure before this leaves them to be checked again."""
    done = set(cache.get(CHECKED_KEY, []))
    done.update(g.key for g in games)
    cache.set(CHECKED_KEY, sorted(done))
