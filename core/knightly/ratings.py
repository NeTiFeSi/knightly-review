"""Ratings on Lichess and Chess.com, and how one reads on the other.

The same player rates higher on Lichess than on Chess.com, by 200–500 points for beginners and less as the rating
grows (Chess.com blitz 500 is Lichess blitz ~1090; 2300 is ~2275). Maia-3 learned from Lichess games, so its
estimates (engine/maia.py) are Lichess ratings: `convert` puts them on Chess.com's scale, for the time control of a
game.

The tables are ChessGoals' "Rating Comparisons" (chessgoals.com/rating-comparison, updated July 2026: active players
of both sites, rating deviation under 150; about half of the players fall within ±70–135 of each value). Both use
Chess.com blitz as the common column, so a rating goes through it: Chess.com rapid → Chess.com blitz → Lichess rapid.
Between rows the values are interpolated; outside the table (Chess.com blitz 500–3000) the end rows' slope goes on.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path

from .model import Game

LICHESS, CHESSCOM = "lichess", "chesscom"
SITES = (LICHESS, CHESSCOM)

# Also read by the card (card/src/ratings.ts). Chess.com blitz is the common column.
_TABLE: dict[str, dict[str, Sequence[int]]] = json.loads(
    Path(__file__).with_name("ratings.json").read_text(encoding="utf-8")
)
_PIVOT = _TABLE[CHESSCOM]["blitz"]


def pool(site: str, time_class: str) -> str:
    """The column of `site`'s table for a game's time class (Lichess's or Chess.com's names). Chess.com has no
    classical pool (its rapid covers it); daily and correspondence games, and unknown ones, read as rapid and blitz."""
    tc = (time_class or "").lower()
    if tc in ("ultrabullet", "bullet"):
        return "bullet"
    if tc == "blitz" or not tc:
        return "blitz"
    if tc == "classical" and site == LICHESS:
        return "classical"
    return "rapid"


def _interp(x: float, xs: Sequence[float], ys: Sequence[float]) -> float:
    """y at x, linear between the points (xs increasing), and along the end segments outside them."""
    i = 1
    while i < len(xs) - 1 and x > xs[i]:
        i += 1
    x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
    return y0 + (x - x0) * (y1 - y0) / (x1 - x0)


def convert(rating: float, source: str, target: str, time_class: str = "") -> float:
    """`rating` on `source` (LICHESS or CHESSCOM) as it reads on `target`, for games of `time_class`. Any other
    site (a PGN file) counts as Lichess."""
    source = source if source in SITES else LICHESS
    target = target if target in SITES else LICHESS
    if source == target:
        return float(rating)
    pivot = _interp(rating, _TABLE[source][pool(source, time_class)], _PIVOT)
    return _interp(pivot, _PIVOT, _TABLE[target][pool(target, time_class)])


def near(rating: float, source: str, target: str, time_class: str = "") -> float:
    """`convert`, but outside the table the difference to its end stays as it is. The end rows' slope can be steep:
    Lichess classical 900 would be Chess.com rapid −741."""
    if source not in SITES or source == target:
        return convert(rating, source, target, time_class)
    column = _TABLE[source][pool(source, time_class)]
    inside = min(max(rating, column[0]), column[-1])
    return convert(inside, source, target, time_class) + rating - inside


def home_site(games: Iterable[Game]) -> str:
    """The site most of these games (yours) come from: the scale your ratings are in. Lichess on a tie or when
    none comes from either."""
    n = Counter(g.source for g in games if g.source in SITES)
    return CHESSCOM if n[CHESSCOM] > n[LICHESS] else LICHESS


def main_time_class(games: Iterable[Game]) -> str:
    """The time class most of these games were played at ("" when none says)."""
    n = Counter(g.time_class for g in games if g.time_class)
    return n.most_common(1)[0][0] if n else ""


def of_game(lichess_rating: float, game: Game) -> float:
    """A Lichess-scale rating (a Maia-3 estimate) as it reads where `game` was played, at its time control."""
    return convert(lichess_rating, LICHESS, game.source, game.time_class)


def site_of(setting: str, games: Iterable[Game]) -> str:
    """A site setting (LICHESS, CHESSCOM, or "" for automatic) resolved against your games (`home_site`)."""
    return setting if setting in SITES else home_site(games)
