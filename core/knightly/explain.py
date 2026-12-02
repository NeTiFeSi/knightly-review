"""The `[%why]` text of every move of a card (issues #38 and #78): each move's line against one other line.

A move that is not the best one is compared with the best move; the best move is compared with the alternative
(the card's played move when that is not the best, else the next best move). A line is the move and its principal
variation from the card's root search (`Choice.pv`, cached with the search: no engine call here). The two lines of
a comparison are cut to the same length, so both end with the same side to move, and the captures still pending
at their ends are played out (`material.exchange`) before they are counted.

A tactical move (`pillars.is_tactical`: a forced mate, or a material change of at least a minor piece once the
captures after it are over) is told by the tactic, with the pieces named. Everything is seen from the side to move
at the card's root, which is the side the user plays there.

A card about a forced mate (some move mates, the move played is mated, or every move is) is told apart, in plain
words about the mate (`mates.py`), without the comparison.
"""

from __future__ import annotations

import chess

from . import mates
from .material import evaluate, exchange, material
from .model import CardSpec, Choice
from .pillars import PIECES, checks, counts, is_tactical
from .why import LineFacts, compare_text, tactic_text

__all__ = ["card_texts"]


def _line(c: Choice) -> list[str]:
    """The moves of `c`'s line: the move, then the rest of its principal variation."""
    return list(c.pv) if c.pv and c.pv[0] == c.move else [c.move]


def _mate(c: Choice, me: chess.Color) -> int | None:
    """The forced mate of `c`'s line from `me`'s side (positive: `me` mates)."""
    if c.score.mate is None:
        return None
    return c.score.mate if me == chess.WHITE else -c.score.mate


def _balance(board: chess.Board, me: chess.Color) -> dict[int, int]:
    return {pt: len(board.pieces(pt, me)) - len(board.pieces(pt, not me)) for pt in PIECES}


def _facts(root: chess.Board, c: Choice, plies: int, me: chess.Color) -> LineFacts:
    """What the first `plies` moves of `c`'s line lead to, once the captures still pending there are over."""
    moves = [chess.Move.from_uci(u) for u in _line(c)[:plies]]
    b = root.copy(stack=False)
    for m in moves:
        b.push(m)
    for m in exchange(b):
        b.push(m)
    given, received = checks(root, moves, me)
    return LineFacts(_balance(b, me), counts(b, me), given, received, _mate(c, me))


def _tactic(root: chess.Board, c: Choice, me: chess.Color) -> str | None:
    """The tactic sentence of `c`, or None when its line is not tactical."""
    after = root.copy(stack=False)
    after.push_uci(c.move)
    static = -material(after, after.turn)
    settled = -evaluate(after)
    mate = _mate(c, me)
    if not is_tactical(mate is not None, static, settled):
        return None
    san = _san(root, c)
    if mate is not None:
        return tactic_text(san, {}, {}, mate)
    for m in exchange(after):
        after.push(m)
    before, now = _balance(root, me), _balance(after, me)
    won = {pt: now[pt] - before[pt] for pt in PIECES if now[pt] > before[pt]}
    lost = {pt: before[pt] - now[pt] for pt in PIECES if now[pt] < before[pt]}
    return tactic_text(san, won, lost)


def _compare(root: chess.Board, c: Choice, other: Choice, me: chess.Color) -> str:
    plies = min(len(_line(c)), len(_line(other)))
    a, b = _facts(root, c, plies, me), _facts(root, other, plies, me)
    return compare_text(_san(root, c), _san(root, other), a, b)


def _san(root: chess.Board, c: Choice) -> str:
    return root.san(chess.Move.from_uci(c.move))


def card_texts(root: chess.Board, card: CardSpec) -> dict[str, str]:
    """The `[%why]` text of each move of `card` (its played move and its alternatives), by UCI. A move whose text is
    empty keeps the card's plain comment. `root` is the position the card's moves are played from."""
    me = root.turn
    moves = [card.played, *card.alternatives]
    if (mate := mates.card_texts(root, card)) is not None:
        return mate
    if len(moves) < 2:
        return {c.move: "" for c in moves}
    white = me == chess.WHITE
    best = max(moves, key=lambda c: c.score.win_pct(white))  # the first of equals: the played move, then best first
    rest = [c for c in moves if c is not best]
    alternative = card.played if card.played is not best else max(rest, key=lambda c: c.score.win_pct(white))
    out: dict[str, str] = {}
    for c in moves:
        tactic = _tactic(root, c, me)
        if tactic is not None:
            out[c.move] = tactic
        else:
            out[c.move] = _compare(root, c, alternative if c is best else best, me)
    return out
