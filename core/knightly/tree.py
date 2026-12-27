"""Annotate one game in place: a NAG and an evaluation on every move, and under every ?!, ? and ?? the ! moves. Only
Stockfish's best one is followed, by the reply Maia-3 finds most likely; the others are leaves. `add_move`, `add_best`
and `add_replies` grow the tree where the player asks for it.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

import chess
import chess.pgn

from . import comments, moveinfo, nags, reach
from .engine.search import Searcher
from .winpct import of_game_over

REPLY_MASS = 0.80


class Policy(Protocol):
    def policy(self, board: chess.Board, self_elo: int, oppo_elo: int) -> list[tuple[chess.Move, float]]: ...


class Annotator:
    def __init__(
        self,
        searchers: Searcher | Sequence[Searcher],
        maia: Policy,
        ratings: dict[chess.Color, int],
        scale: reach.Scale = float,
        own: Mapping[chess.Color, int] | None = None,
    ):
        """With several searchers (each with its own engine), that many moves and lines are worked on at once. `scale`:
        how a rating of Maia-3's scale, which `ratings` are on, reads where the game was played. `own`: the players'
        ratings there, when known: converted there and back they can be a point off."""
        found = [searchers] if isinstance(searchers, Searcher) else list(searchers)
        self._free: queue.SimpleQueue[Searcher] = queue.SimpleQueue()
        for s in found:
            self._free.put(s)
        self._workers = len(found)
        self._local = threading.local()
        self.maia, self.ratings, self.scale = maia, ratings, scale
        self.said = {color: round(scale(r)) for color, r in ratings.items()} | dict(own or {})  # what the comments give
        self._policies: dict[tuple, list[tuple[chess.Move, float]]] = {}

    @property
    def search(self) -> Searcher:
        return self._local.searcher

    def _each(self, job: Callable, items: Sequence) -> list:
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

    def annotate(self, game: chess.pgn.Game, mine: chess.Color | None = None) -> None:
        """`mine`: your side, whose mistakes also get told apart into expected and unexpected for your rating."""
        mainline = list(game.mainline())
        marked = self._mark_all([(n, None) for n in mainline])
        mistakes = [n for n, nag in zip(mainline, marked, strict=True) if nag in nags.BAD]
        self.explain([n for n in mistakes if n.parent.turn() == mine])
        positions = self._each(lambda n: self.search.position(n.parent.board()), mistakes)
        alts, replies = [], []
        for node, pos in zip(mistakes, positions, strict=True):
            for move in pos.good:
                if node.parent.has_variation(move):
                    continue
                alt = node.parent.add_variation(move)
                alts.append(alt)
                board = alt.board()
                if move == pos.best_move and not board.is_game_over():
                    reply, p = self._policy(board)[0]
                    replies.append((alt.add_variation(reply), p))
        self._mark_all([*((n, None) for n in alts), *replies])
        self._each(self._reach, [n.parent for n in mistakes if n.parent.turn() == mine])

    def _reach(self, node: chess.pgn.GameNode) -> None:
        """On the ! moves at `node`, the rating from which Maia-3 expects them."""
        board = node.board()
        mine, theirs = self.ratings[board.turn], self.ratings[not board.turn]
        good = [m for m in self.search.position(board).good if node.has_variation(m)]
        found = reach.found_from(lambda r: self.maia.policy(board, r, theirs), good, mine, self.scale)
        for move, rating in found.items():
            child = node.variation(move)
            child.comment = moveinfo.put(child.comment, {**moveinfo.read(child.comment), "from": rating})

    def explain(self, moves: list[chess.pgn.ChildNode]) -> None:
        """On each of the annotated `moves` that is a mistake or merely playable, a comment saying so: for a mistake,
        whether Maia-3 expects it at the mover's rating. A move that has the comment is left alone."""
        self._each(self._explain, moves)

    def _explain(self, node: chess.pgn.ChildNode) -> None:
        info = moveinfo.read(node.comment)
        board = node.parent.board()
        if info.get("why") or board.legal_moves.count() < 2:
            return
        pos = self.search.position(board)
        if not pos.good:
            return
        # The mark the move already has: another search could put it on the other side of a threshold.
        nag = next((n for n in node.nags if n in nags.BAD), 0)
        if nag:
            text, gap = self._error(board, node.move, nag, pos.good)
            if gap is not None:
                info["gap"] = gap
        elif node.move not in pos.good and nags.INTERESTING not in node.nags:
            text = comments.of_playable(board.san(pos.best_move))
        else:
            return
        said = " ".join(t for t in (moveinfo.words(node.comment), text) if t)
        node.comment = moveinfo.put(moveinfo.with_text(node.comment, said), {**info, "why": 1})

    def _error(
        self, board: chess.Board, move: chess.Move, nag: int, good: Sequence[chess.Move]
    ) -> tuple[str, int | None]:
        """The comment, and how far above the player's rating a good move is expected, on Maia-3's scale."""
        mine, theirs = self.ratings[board.turn], self.ratings[not board.turn]

        def compare(policy: list[tuple[chess.Move, float]]) -> tuple[float, chess.Move, float]:
            p = dict(policy)
            likeliest = max(good, key=lambda m: p.get(m, 0.0))
            return p.get(move, 0.0), likeliest, p.get(likeliest, 0.0)

        played, likeliest, best = compare(self._policy(board))
        expected = played > best
        found_at = gap = None
        if expected:
            for rating in reach.above(mine):
                there, _, found = compare(self.maia.policy(board, rating, theirs))
                if found >= there:
                    found_at = reach.shown(rating, mine, self.scale)
                    gap = reach.shown(rating, mine, float) - mine
                    break
        said = comments.of_error(nag, self.said[board.turn], played, board.san(likeliest), best, expected, found_at)
        return said, gap

    def _mark_all(self, moves: Sequence[tuple[chess.pgn.ChildNode, float | None]]) -> list[int]:
        return self._each(lambda job: self._mark(*job), moves)

    def add_move(self, node: chess.pgn.GameNode, move: chess.Move) -> chess.pgn.ChildNode:
        """`move` as a variation of `node`, annotated; the variation that is already there otherwise."""
        if node.has_variation(move):
            return node.variation(move)
        child = node.add_variation(move)
        self._mark_all([(child, None)])
        return child

    def add_best(self, node: chess.pgn.GameNode) -> None:
        """The ! moves at `node` (the best move, when every move holds)."""
        board = node.board()
        if board.is_game_over():
            return
        pos = self._each(lambda b: self.search.position(b), [board])[0]
        new = [node.add_variation(m) for m in pos.good or (pos.best_move,) if not node.has_variation(m)]
        self._mark_all([(n, None) for n in new])

    def add_replies(self, node: chess.pgn.GameNode) -> None:
        """The moves Maia-3 expects at `node`, most likely first, up to `REPLY_MASS`."""
        board = node.board()
        if board.is_game_over():
            return
        new = [(node.add_variation(m), p) for m, p in self._likely(board) if not node.has_variation(m)]
        self._mark_all(new)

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
        node.nags = {nag} - {0}
        text = comments.of_move(
            board,
            pos,
            ev,
            nag,
            probability=probability,
            trap=trap,
            rating=self.said[mover],
            opponent_rating=self.said[not mover],
        )
        if reply is not None:
            if nag == nags.BRILLIANT:  # its own sentence is how often the move is played
                text = "The only move."
            text = " ".join(t for t in (comments.of_reply(reply, self.said[mover]), text) if t)
        clock = node.clock()
        node.comment = text
        node.set_eval(shown.pov(), self.search.depth)
        node.set_clock(clock)
        info = moveinfo.of_move(
            move, after, pos.best, ev, list(pos.lines), self._policy(board), self.maia, self.ratings
        )
        node.comment = moveinfo.put(node.comment, info)
        if node.is_mainline():
            policy = dict(self._policy(board))
            rare = sum(policy.get(m, 0.0) < nags.RARE for m in pos.good)
            node.comment += " " + moveinfo.best(pos.good, pos.only, rare)
        return nag
