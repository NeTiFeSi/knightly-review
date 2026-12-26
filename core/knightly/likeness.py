"""The ratings whose players' moves a player's moves in a game resemble, by Maia-3, and how the game's comment says it."""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Sequence
from typing import Any

import chess.pgn

from . import moveinfo, ratings

ELO_GRID = range(800, 2601, 200)
ELO_MIN_MOVES = 10
LIKE = "Played (Maia-3, Lichess ratings):"
_SITES = {ratings.CHESSCOM: "Chess.com"}  # any other game reads on Lichess's scale
_LIKE_ONE = re.compile(r"(you|opponent) like (\d+)–(\d+)")
_RAW = re.compile(r"\s*\[%like([^\]]*)\]")
_RAW_ONE = re.compile(r"(you|opponent)=(\d+)-(\d+)")
_LIKE = re.compile(re.escape(LIKE) + r"(?:,? (?:you|opponent) like \d+–\d+)+")


def elo_range(nodes: Sequence[chess.pgn.ChildNode], maia: Any, opponent: int) -> tuple[int, int] | None:
    """The ratings (Lichess's scale) at which Maia-3 finds these moves likely: the middle 80 % of the posterior,
    from a flat prior."""
    if len(nodes) < ELO_MIN_MOVES:
        return None
    logs = []
    for rating in ELO_GRID:
        total = 0.0
        for node in nodes:
            p = dict(maia.policy(node.parent.board(), rating, opponent)).get(node.move, 0.0)
            total += math.log(max(p, 1e-4))
        logs.append(total)
    top = max(logs)
    weights = [math.exp(x - top) for x in logs]
    grid = list(ELO_GRID)
    # spread between the grid's points, to read the quantiles off it
    fine = list(range(grid[0], grid[-1] + 1, 50))
    dense = []
    for r in fine:
        i = min(len(grid) - 2, (r - grid[0]) // 200)
        t = (r - grid[i]) / 200
        dense.append(weights[i] * (1 - t) + weights[i + 1] * t)
    whole, reached = sum(dense), list(zip(fine, itertools.accumulate(dense), strict=True))
    low = next((r for r, total in reached if total >= 0.1 * whole), fine[0])
    high = next((r for r, total in reached if total >= 0.9 * whole), fine[-1])
    return round(low / 100) * 100, round(high / 100) * 100


def say_like(comment: str, ranges: dict[str, tuple[int, int]], source: str, time_class: str) -> tuple[str, str]:
    """The sentence that gives the `ranges` of `elo_range` on the scale of the game's site, and the last move's `comment`
    with what `played_like` needs: on Lichess's scale the sentence itself, else a command with the ranges as they were."""

    def here(rating: int) -> int:
        there = ratings.near(rating, ratings.LICHESS, source, time_class)
        return max(1, round(there / 100)) * 100

    site = _SITES.get(source)
    if site is None:
        return f"{LIKE} {_ranges(ranges)}.", comment
    raw = " ".join(f"{who}={low}-{high}" for who, (low, high) in ranges.items())
    said = _ranges({who: (here(low), here(high)) for who, (low, high) in ranges.items()})
    return f"{LIKE.replace('Lichess', site)} {said}.", f"{_RAW.sub('', comment)} [%like {raw}]".strip()


def _ranges(ranges: dict[str, tuple[int, int]]) -> str:
    return ", ".join(f"{who} like {low}–{high}" for who, (low, high) in ranges.items())


def played_like(comment: str) -> dict[str, tuple[int, int]]:
    """The ranges of `elo_range` that the comment of a game's last move gives, of "you" and "opponent"."""
    raw = _RAW.search(comment)
    if raw:
        return {who: (int(low), int(high)) for who, low, high in _RAW_ONE.findall(raw[1])}
    said = _LIKE.search(moveinfo.words(comment))
    return {who: (int(low), int(high)) for who, low, high in _LIKE_ONE.findall(said[0])} if said else {}
