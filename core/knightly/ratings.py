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

from collections import Counter
from collections.abc import Iterable, Sequence

from .model import Game

LICHESS, CHESSCOM = "lichess", "chesscom"
SITES = (LICHESS, CHESSCOM)

# Chess.com blitz, the common column.
_PIVOT = (500, 600, 700, 800, 900, 1000, 1100, 1150, 1200, 1250, 1300, 1350, 1400, 1450, 1500, 1550, 1600, 1650)
_PIVOT += (1700, 1750, 1800, 1850, 1900, 1950, 2000, 2100, 2200, 2300, 2400, 2500, 2600, 2700, 2800, 2900, 3000)
_TABLE: dict[str, dict[str, Sequence[int]]] = {
    CHESSCOM: {
        "blitz": _PIVOT,
        "bullet": (550, 615, 685, 760, 840, 920, 1010, 1055, 1100, 1145, 1195, 1240, 1290, 1340, 1385, 1435, 1485)
        + (1540, 1590, 1640, 1690, 1745, 1795, 1850, 1900, 2005, 2110, 2215, 2320, 2425, 2530, 2630, 2725)
        + (2825, 2915),
        "rapid": (815, 905, 995, 1085, 1170, 1255, 1340, 1380, 1420, 1460, 1500, 1540, 1580, 1620, 1655, 1690, 1730)
        + (1765, 1800, 1835, 1870, 1900, 1935, 1965, 1995, 2055, 2110, 2165, 2215, 2260, 2300, 2340, 2375)
        + (2405, 2430),
    },
    LICHESS: {
        "blitz": (1090, 1160, 1225, 1290, 1360, 1425, 1490, 1525, 1555, 1590, 1620, 1655, 1685, 1720, 1755, 1785)
        + (1820, 1850, 1885, 1915, 1950, 1980, 2015, 2045, 2080, 2145, 2210, 2275, 2340, 2410, 2475, 2540, 2610)
        + (2675, 2745),
        "bullet": (1060, 1120, 1180, 1240, 1305, 1375, 1445, 1480, 1515, 1550, 1585, 1625, 1660, 1700, 1735, 1775)
        + (1815, 1855, 1890, 1930, 1970, 2010, 2050, 2095, 2135, 2215, 2300, 2380, 2465, 2550, 2635, 2715, 2800)
        + (2885, 2970),
        "rapid": (1290, 1360, 1425, 1490, 1555, 1615, 1680, 1710, 1740, 1765, 1795, 1825, 1850, 1880, 1905, 1935)
        + (1960, 1990, 2015, 2040, 2065, 2090, 2115, 2140, 2165, 2215, 2260, 2310, 2355, 2400, 2445, 2490, 2530)
        + (2575, 2615),
        "classical": (1505, 1540, 1575, 1610, 1650, 1690, 1730, 1750, 1770, 1795, 1815, 1835, 1860, 1880, 1900)
        + (1925, 1945, 1970, 1990, 2015, 2035, 2055, 2080, 2100, 2120, 2165, 2205, 2245, 2280, 2320, 2350, 2385)
        + (2415, 2440, 2465),
    },
}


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
