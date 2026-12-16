"""A game played out against Maia-3 from a position of one of your games, and that game as one of yours to keep."""

from __future__ import annotations

import random
import time
import uuid
from collections.abc import Sequence
from typing import Any

import chess
import chess.pgn

from . import explore
from .model import Game
from .options import Options


class Match:
    def __init__(self, source: chess.pgn.Game, kind: str, path: Sequence[str], mine: chess.Color):
        """You play `mine` from the position that the UCI moves of `path` lead to in `source`, a game from `kind`
        ("lichess", "chesscom" or "pgn"). Maia-3 plays the other side, at that player's rating."""
        self.headers = source.headers
        self.ratings = explore.game_ratings(source.headers, kind)
        self.mine = mine
        self.board = explore.find(source, path).board()
        self.start = len(self.board.move_stack)
        self.resigned = False

    @property
    def rating(self) -> int:
        return self.ratings[not self.mine]

    def outcome(self) -> chess.Outcome | None:
        if self.resigned:
            return chess.Outcome(chess.Termination.VARIANT_LOSS, not self.mine)
        return self.board.outcome(claim_draw=True)

    def move(self, uci: str) -> None:
        if self.outcome() or self.board.turn != self.mine:
            raise ValueError("it is not your move")
        self.board.push(self.board.parse_uci(uci))

    def reply(self, maia: Any, rng: random.Random | Any = random) -> None:
        """Maia-3's move, drawn from how often players of its rating play each one."""
        if self.outcome() or self.board.turn == self.mine:
            return
        policy = maia.policy(self.board, self.rating, self.ratings[self.mine])
        moves, weights = zip(*policy, strict=True)
        self.board.push(rng.choices(moves, weights)[0])

    def resign(self) -> None:
        if not self.outcome():
            self.resigned = True

    def said(self) -> str:
        """How the game ended, for the player; empty while it goes on."""
        out = self.outcome()
        if out is None:
            return ""
        if self.resigned:
            return "You resigned."
        if out.winner is None:
            return f"Draw: {out.termination.name.lower().replace('_', ' ')}."
        return "Checkmate. You won." if out.winner == self.mine else "Checkmate. Maia-3 won."

    def game(self, opts: Options, now: float | None = None) -> Game:
        """The finished game, to store with your others: the moves that led to the position and the ones played."""
        out = self.outcome()
        if out is None:
            raise ValueError("the game is not over")
        if not opts.accounts:
            raise ValueError("no account is set up")
        if self.board.root() != chess.Board():
            raise ValueError("only games that start from the initial position can be saved")
        names = {a.name.lower(): a.name for a in opts.accounts}
        was = self.headers.get("White" if self.mine else "Black", "").lower()
        me = names.get(was, opts.accounts[0].name)
        maia = f"Maia-3 {self.rating}"
        white, black = (me, maia) if self.mine else (maia, me)
        return Game(
            source="pgn",
            id=f"maia-{uuid.uuid4().hex[:12]}",
            url=self.headers.get("Site", ""),
            white=white,
            black=black,
            user_is_white=self.mine,
            end_ts=int(time.time() if now is None else now),
            result=out.result(),
            moves=[m.uci() for m in self.board.move_stack],
            white_elo=str(self.ratings[chess.WHITE]),
            black_elo=str(self.ratings[chess.BLACK]),
            event="Played from a position against Maia-3",
            start_ply=self.start,
        )
