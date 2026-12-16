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
from .sources.pgn import time_control

FIRST_MOVE_BONUS = 10.0  # seconds more for whoever moves first: opening the board and taking the position in


class Match:
    def __init__(self, source: chess.pgn.Game, kind: str, path: Sequence[str], mine: chess.Color):
        """You play `mine` from the position that the UCI moves of `path` lead to in `source`, a game from `kind`
        ("lichess", "chesscom" or "pgn"). Maia-3 plays the other side, at that player's rating."""
        self.headers = source.headers
        self.ratings = explore.game_ratings(source.headers, kind)
        self.mine = mine
        node = explore.find(source, path)
        self.board = node.board()
        self.start = len(self.board.move_stack)
        self.resigned = False
        self.flagged = False
        self.base, self.increment = time_control(source.headers.get("TimeControl", ""))
        # Seconds left for each side, None for a game without a time control; `since` is when the clock was started.
        self.left: dict[chess.Color, float] | None = None
        self.since: float | None = None
        self.clocks: list[float] = []  # after each move, while every move so far has one
        before: list[float | None] = []
        while isinstance(node, chess.pgn.ChildNode):
            before.append(node.clock())
            node = node.parent
        before.reverse()
        if all(c is not None for c in before):
            self.clocks = [float(c) for c in before if c is not None]
        if self.base:
            self.left = {chess.WHITE: self.base, chess.BLACK: self.base}
            for ply, clock in enumerate(before):
                if clock is not None:
                    self.left[ply % 2 == 0] = clock
            self.left[self.board.turn] += FIRST_MOVE_BONUS

    def start_clock(self, now: float) -> None:
        if self.left is not None and self.since is None:
            self.since = now

    def remaining(self, color: chess.Color, now: float) -> float | None:
        if self.left is None:
            return None
        running = self.since is not None and self.board.turn == color and not self.outcome()
        return max(0.0, self.left[color] - (now - self.since if running else 0))

    def tick(self, now: float) -> bool:
        """Whether the side to move has just run out of time."""
        if self.flagged or self.outcome() or self.left is None or self.remaining(self.board.turn, now):
            return False
        self.left[self.board.turn] = 0.0
        self.flagged = True
        return True

    def _push(self, move: chess.Move, now: float) -> None:
        mover = self.board.turn
        complete = len(self.clocks) == len(self.board.move_stack)
        if self.left is not None and self.since is not None:
            self.left[mover] = max(0.0, self.left[mover] - (now - self.since)) + self.increment
            self.since = now
        self.board.push(move)
        if complete and self.left is not None:
            self.clocks.append(round(self.left[mover], 1))

    @property
    def rating(self) -> int:
        return self.ratings[not self.mine]

    def outcome(self) -> chess.Outcome | None:
        if self.flagged:
            winner = not self.board.turn
            if self.board.has_insufficient_material(winner):
                return chess.Outcome(chess.Termination.INSUFFICIENT_MATERIAL, None)
            return chess.Outcome(chess.Termination.VARIANT_LOSS, winner)
        if self.resigned:
            return chess.Outcome(chess.Termination.VARIANT_LOSS, not self.mine)
        return self.board.outcome(claim_draw=True)

    def move(self, uci: str, now: float = 0.0) -> None:
        self.tick(now)
        if self.outcome() or self.board.turn != self.mine:
            raise ValueError("it is not your move")
        self._push(self.board.parse_uci(uci), now)

    def thinking_time(self, now: float, rng: random.Random | Any = random) -> float:
        """How long Maia-3 takes over its move: a share of what it has left, as a player would."""
        left = self.remaining(not self.mine, now)
        if left is None:
            return 0.6
        wanted = (left / 40 + self.increment / 2) * rng.uniform(0.4, 1.6)
        return min(wanted, left / 5, 8.0)

    def reply(self, maia: Any, rng: random.Random | Any = random, now: Any = lambda: 0.0) -> None:
        """Maia-3's move, drawn from how often players of its rating play each one."""
        if self.outcome() or self.board.turn == self.mine:
            return
        policy = maia.policy(self.board, self.rating, self.ratings[self.mine])
        moves, weights = zip(*policy, strict=True)
        move = rng.choices(moves, weights)[0]
        if not self.outcome() and not self.tick(now()):
            self._push(move, now())

    def resign(self) -> None:
        if not self.outcome():
            self.resigned = True

    def said(self) -> str:
        """How the game ended, for the player; empty while it goes on."""
        out = self.outcome()
        if out is None:
            return ""
        if self.flagged:
            if out.winner is None:
                return "Draw: time ran out against insufficient material."
            return "Maia-3 ran out of time. You won." if out.winner == self.mine else "You ran out of time."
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
            clocks=list(self.clocks) if len(self.clocks) == len(self.board.move_stack) else [],
            clock_start=self.base,
            clock_increment=self.increment,
            termination="outoftime" if self.flagged else "resign" if self.resigned else "",
        )
