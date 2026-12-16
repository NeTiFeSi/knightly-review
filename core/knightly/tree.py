"""Annotate one game in place: a NAG and an evaluation on every move, and under every ?!, ? and ?? the ! moves, the
opponent's likely replies (Maia-3), the ! answers to those, and so on until the line settles.

In a line, the side that made the mistake plays ! moves and its opponent plays Maia-3's moves. A line ends when the
game is over, when it is stable, at `MAX_PLIES`, or after a set of more than `WIDE` moves.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

import chess
import chess.pgn

from . import comments, nags
from .engine.search import Searcher
from .winpct import Eval, of_game_over

MAX_PLIES = 8  # of a line, the alternative to the mistake being its first
WIDE = 5  # a set with more moves than this is annotated and not followed
REPLY_MASS = 0.80
STABLE_PLIES = 4  # two moves per side
STABLE_RANGE = 2.0


class Policy(Protocol):
    def policy(self, board: chess.Board, self_elo: int, oppo_elo: int) -> list[tuple[chess.Move, float]]: ...


class Annotator:
    def __init__(self, searchers: Searcher | Sequence[Searcher], maia: Policy, ratings: dict[chess.Color, int]):
        """With several searchers (each with its own engine), that many moves and lines are worked on at once."""
        found = [searchers] if isinstance(searchers, Searcher) else list(searchers)
        self._free: queue.SimpleQueue[Searcher] = queue.SimpleQueue()
        for s in found:
            self._free.put(s)
        self._workers = len(found)
        self._local = threading.local()
        self.maia, self.ratings = maia, ratings
        self._evals: dict[chess.pgn.GameNode, Eval] = {}
        self._policies: dict[tuple, list[tuple[chess.Move, float]]] = {}

    @property
    def search(self) -> Searcher:
        return self._local.searcher

    def _each(self, job: Callable, items: list) -> list:
        """`job(item)` for every item, each on a thread that has a searcher to itself."""

        def one(item):
            self._local.searcher = self._free.get()
            try:
                return job(item)
            finally:
                self._free.put(self._local.searcher)

        with ThreadPoolExecutor(self._workers) as pool:
            futures = [pool.submit(one, item) for item in items]
            try:
                return [f.result() for f in futures]
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise

    def annotate(self, game: chess.pgn.Game) -> None:
        mainline = list(game.mainline())
        marked = self._each(self._mark, mainline)
        mistakes = [n for n, nag in zip(mainline, marked, strict=True) if nag in nags.BAD]
        good = self._each(lambda n: self.search.position(n.parent.board()).good, mistakes)
        lines = []
        for node, moves in zip(mistakes, good, strict=True):
            for move in moves:
                if not node.parent.has_variation(move):
                    lines.append((node.parent.add_variation(move), len(moves) > WIDE))
        self._each(lambda job: self._line(*job), lines)

    def _line(self, alt: chess.pgn.ChildNode, wide: bool) -> None:
        self._mark(alt)
        if wide:
            self._replies(alt, 1)
        else:
            self._after_best(alt, 1)

    def _policy(self, board: chess.Board) -> list[tuple[chess.Move, float]]:
        key = (board.fen(), tuple(board.move_stack[-7:]))
        if key not in self._policies:
            me = board.turn
            self._policies[key] = self.maia.policy(board, self.ratings[me], self.ratings[not me])
        return self._policies[key]

    def _likely(self, board: chess.Board) -> list[tuple[chess.Move, float]]:
        out, total = [], 0.0
        for move, p in self._policy(board):
            out.append((move, p))
            total += p
            if total >= REPLY_MASS:
                break
        return out

    def _trap(self, board: chess.Board) -> float:
        """The share of Maia-3's probability on moves at `board` that are ? or ??, counted until it is known to be
        over half or not."""
        best = self.search.position(board).best
        mistakes = fine = 0.0
        for move, p in self._policy(board):
            if nags.bad(best, self.search.move(board, move), board.turn) in (nags.MISTAKE, nags.BLUNDER):
                mistakes += p
            else:
                fine += p
            if mistakes > nags.TRAP or fine >= 1 - nags.TRAP:
                break
        return mistakes

    def _mark(self, node: chess.pgn.ChildNode, reply: float | None = None) -> int:
        """NAG, evaluation and comment of `node`'s move. `reply`: Maia-3's probability, for a move shown as a likely
        reply. Returns the NAG."""
        board = node.parent.board()
        move, mover = node.move, board.turn
        pos = self.search.position(board)
        ev = self.search.move(board, move)
        after = node.board()
        probability = trap = 0.0
        nag = 0
        if board.legal_moves.count() > 1:
            nag = nags.bad(pos.best, ev, mover)
            if not nag:
                good = move in pos.good
                probability = next((p for m, p in self._policy(board) if m == move), 0.0)
                nag = nags.refined(pos.best, ev, mover, good=good, only=pos.only, probability=probability, trap=0.0)
                may_trap = nag in (0, nags.GOOD) and nags.loss(pos.best, ev, mover) <= nags.INACCURACY
                if may_trap and not after.is_game_over():
                    trap = self._trap(after)
                    nag = nags.refined(
                        pos.best, ev, mover, good=good, only=pos.only, probability=probability, trap=trap
                    )
        shown = of_game_over(after) if after.is_game_over() else ev
        self._evals[node] = shown
        node.nags = {nag} - {0}
        text = comments.of_move(
            board,
            pos,
            ev,
            nag,
            probability=probability,
            trap=trap,
            rating=self.ratings[mover],
            opponent_rating=self.ratings[not mover],
        )
        if reply is not None:
            if nag == nags.BRILLIANT:  # its own sentence is how often the move is played
                text = "The only move." if pos.only else ""
            text = " ".join(t for t in (comments.of_reply(reply, self.ratings[mover]), text) if t)
        clock = node.clock()
        node.comment = text
        node.set_eval(shown.pov())
        node.set_clock(clock)
        return nag

    def _ended(self, node: chess.pgn.ChildNode, ply: int) -> bool:
        if ply >= MAX_PLIES or node.board().is_game_over(claim_draw=True):
            return True
        if ply < STABLE_PLIES:
            return False
        evals, n = [], node
        for _ in range(STABLE_PLIES):
            before = n.parent.board()
            if before.is_capture(n.move) or before.gives_check(n.move):
                return False
            evals.append(self._evals[n].win(chess.WHITE))
            n = n.parent
        start = self._evals.get(n)
        if start is None:  # the game's first position
            start = self.search.position(n.board()).best
        evals.append(start.win(chess.WHITE))
        return max(evals) - min(evals) < STABLE_RANGE

    def _replies(self, node: chess.pgn.ChildNode, ply: int) -> tuple[list, list]:
        """Add the opponent's likely replies to `node` (at `ply`), and the ! moves as well when one of them is a
        mistake. Returns (the replies, the ! moves added)."""
        if self._ended(node, ply):
            return [], []
        board = node.board()
        replies = []
        for move, p in self._likely(board):
            child = node.add_variation(move)
            replies.append((child, self._mark(child, reply=p)))
        added = []
        if any(nag in nags.BAD for _, nag in replies):
            for move in self.search.position(board).good:
                if not node.has_variation(move):
                    child = node.add_variation(move)
                    self._mark(child)
                    added.append(child)
        return [c for c, _ in replies], added

    def _after_best(self, node: chess.pgn.ChildNode, ply: int) -> None:
        """`node` is a ! move at `ply`: the opponent answers."""
        replies, added = self._replies(node, ply)
        if len(replies) <= WIDE:
            for child in replies:
                self._after_reply(child, ply + 1)
        if added:
            good = self.search.position(node.board()).good
            if len(good) <= WIDE:
                for child in added:
                    self._after_reply(child, ply + 1)

    def _after_reply(self, node: chess.pgn.ChildNode, ply: int) -> None:
        """`node` is the opponent's move at `ply`: the ! moves answer it (the best move, when every move holds)."""
        if self._ended(node, ply):
            return
        pos = self.search.position(node.board())
        moves = pos.good or (pos.best_move,)
        children = [node.add_variation(m) for m in moves]
        for child in children:
            self._mark(child)
        for child in children:
            if len(moves) > WIDE:
                self._replies(child, ply + 1)
            else:
                self._after_best(child, ply + 1)
