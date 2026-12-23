"""The comment of an annotated move: fixed sentences filled with the tree's numbers."""

from __future__ import annotations

import re

import chess

from . import nags
from .engine.search import Position
from .winpct import Eval


def _pct(x: float) -> str:
    return f"{x:.0f}%"


def of_move(
    board: chess.Board,
    pos: Position,
    after: Eval,
    nag: int,
    *,
    probability: float,
    trap: float,
    rating: int,
    opponent_rating: int,
) -> str:
    """`board`: the position before the move. `pos`: its search. `after`: the move's evaluation."""
    mover = board.turn
    best, now = pos.best.win(mover), after.win(mover)
    lost = nags.loss(pos.best, after, mover)
    best_san = board.san(pos.best_move)
    mate, kept = pos.best.mate_for(mover), after.mate_for(mover)
    if nag in nags.BAD and mate is not None:
        if kept is None:
            return f"Misses mate in {mate} ({best_san}). Expected score {_pct(best)} → {_pct(now)}."
        if kept > mate:
            return f"Mates in {kept}; {best_san} mates in {mate}."
    if nag in nags.BAD:
        return f"Loses {_pct(lost)} ({_pct(best)} → {_pct(now)}). Best was {best_san}."
    if nag == nags.BRILLIANT:
        return f"The only move. Played by {probability:.0%} of players rated {rating}."
    if nag == nags.ONLY:
        return "The only move: every other loses 10% or more."
    if nag == nags.INTERESTING:
        cost = f"Loses {_pct(lost)}" if round(lost) else "Costs nothing"
        return f"{cost}, and {trap:.0%} of replies at {opponent_rating} are mistakes."
    return ""


def of_reply(probability: float, rating: int) -> str:
    share = "under 1%" if probability < 0.01 else f"{probability:.0%}"
    return f"Played by {share} at {rating}."


KINDS = {nags.DUBIOUS: "inaccuracy", nags.MISTAKE: "mistake", nags.BLUNDER: "blunder"}


def _share(p: float) -> str:
    return "<1%" if p < 0.01 else f"{p:.0%}"


def of_error(
    nag: int, rating: int, played: float, good_san: str, good: float, expected: bool, found_at: int | None
) -> str:
    """How surprising a ?!, ? or ?? is at the mover's rating. `played` and `good`: Maia-3's probability for the move
    and for the likeliest ! move there. `found_at`: the rating from which a ! move is likelier, None for never."""
    kind = KINDS[nag]
    odds = f"Maia-3: {_share(played)} for it, {_share(good)} for {good_san}"
    if not expected:
        article = "an" if kind == "inaccuracy" else "a"
        return f"This is {article} {kind} you wouldn't expect from a player rated {rating} ({odds}). What was your reasoning?"
    lead = f"This {kind} is expected from a player rated {rating} ({odds})."
    if found_at is None:
        return f"{lead} Finding a good move here is only expected from a chess engine."
    return f"{lead} Finding a good move here is only expected from about {found_at}."


_EXPECTED = re.compile(
    r"This is an? \w+ you wouldn't expect from a player rated \d+"
    r"|This \w+ is expected from a player rated (\d+) \([^)]*\)\."
    r" Finding a good move here is only expected from (?:a chess engine|about (\d+))\."
)


def expectation(comment: str) -> tuple[bool, int, int | None] | None:
    """What `of_error` says in `comment`: whether the mistake is expected, and if so, at which rating, and from which a
    good move is (None: for an engine). None when it says nothing."""
    m = _EXPECTED.search(" ".join(comment.split()))
    if not m:
        return None
    return bool(m[1]), int(m[1] or 0), int(m[2]) if m[2] else None


def of_playable(best_san: str) -> str:
    return f"Not a bad move, but better moves were available (best: {best_san})."


_PCT = r"(?:<1|\d+)%"
_KIND = r"(?:inaccuracy|mistake|blunder)"
_ODDS = rf"\(Maia-3: {_PCT} for it, {_PCT} for \S+\)"
# What `of_move` and `of_error` say about a ?!, ? or ??, sentence by sentence.
_ERROR = re.compile(
    "|".join(
        (
            rf"Misses mate in \d+ \(\S+\)\. Expected score {_PCT} → {_PCT}\.",
            r"Mates in \d+; \S+ mates in \d+\.",
            # Games annotated by 0.4 repeat the best move's win % after it.
            rf"Loses {_PCT} \({_PCT} → {_PCT}\)\. Best was \S+(?: \({_PCT}\))?\.",
            rf"This is an? {_KIND} you wouldn't expect from a player rated \d+ {_ODDS}\. What was your reasoning\?",
            rf"This {_KIND} is expected from a player rated \d+ {_ODDS}\.",
            r"Finding a good move here is only expected from (?:a chess engine|about \d+)\.",
        )
    )
)


def without_error(words: str) -> str:
    """A mistake's comment without what was written about it as a mistake: the player's own words stay."""
    return " ".join(_ERROR.sub(" ", words).split())
