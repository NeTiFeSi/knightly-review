"""Your moves against your opponents', over all your annotated games, for each time class (bullet, blitz, rapid…): in
total, by phase, piece, square and time spent; your results, by colour and by opening; and the ratings you and they play
like, by month. `standing` says what stands out.

- accuracy: of a whole game and of its phases, the mean of the games' (Lichess's, of the moves' losses); of a square's
  moves, that of all of them.
- `errors`, `blunder`: the share of the moves marked ?!, ? or ??, and ??. `lost`: the win chance lost per game.
- `good`, `only`, `brilliant`: how many of the positions that offered a !!/□/!/!? move, a single move, or a single move
  Maia-3 gives under 10 %, were met with it. `punish`: of the positions right after a ? or ??, the share where a ! move
  was played.
- by piece, origin and destination: `chosen`, of the positions with a ! move of that kind and another of another kind,
  the share where a ! move of that kind was played; `anyway` and `anyway_error`, of the positions with ! moves, none of
  that kind though one could be played, the share where it was played at all and where it was played as a ?!, ? or ??.
- `unexpected`: of the ?!, ? and ??, the share where Maia-3 finds a good move at least as likely at the mover's rating,
  as the comment on the card says.
- `like`: the rating whose players' moves these resemble, by Maia-3: the games' estimates (see `summary.elo_range`)
  pooled, the narrower counting more. `rating`: the mean real rating in the same games. Both on the scale of `scale`,
  the site most of the games come from, and by its time classes.
- by the clocks: `think:0` to `think:3`, the middlegame's moves by the time spent on them (`THINK`); `trouble`, the share
  of the moves made with little time left, and those moves.
- `conversion`: of the games where a side was winning (80 %), those it won.
"""

from __future__ import annotations

import io
import logging
import math
import re
import statistics
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chess
import chess.pgn

from . import moveinfo, nags, openings, pgnfiles, ratings, standing, summary
from .sources import pgn

log = logging.getLogger(__name__)

SIDES = ("you", "them")
GOOD_MARKS = frozenset({nags.GOOD, nags.BRILLIANT, nags.ONLY, nags.INTERESTING})
KINDS = ("piece:", "from:", "to:")
WINNING = 80.0
TROUBLE = 0.10  # of the starting clock
# seconds that part the moves by the time spent on them: what is fast depends on the time control
THINK = {"bullet": (1, 3, 8), "blitz": (2, 5, 15), "rapid": (3, 10, 30)}
SPREAD = 2.563  # standard deviations in the middle 80 % of a normal distribution
NARROWEST = 100  # a range's width: they are rounded to 100
CUT_OFF = 600  # at least the width of a range that ends where Maia-3's ratings do: the usual one
CLASSES = frozenset({"ultrabullet", "bullet", "blitz", "rapid", "classical", "correspondence", "daily"})
PIECES = {
    chess.PAWN: "pawn",
    chess.KNIGHT: "knight",
    chess.ROOK: "rook",
    chess.QUEEN: "queen",
    chess.KING: "king",
}


def piece(board: chess.Board, move: chess.Move) -> str:
    kind = board.piece_type_at(move.from_square)
    if kind == chess.BISHOP:
        light = chess.BB_SQUARES[move.from_square] & chess.BB_LIGHT_SQUARES
        return "bishop_light" if light else "bishop_dark"
    return PIECES[kind]


def _keys(board: chess.Board, move: chess.Move, phase: str) -> tuple[str, ...]:
    return (
        "all",
        f"phase:{phase}",
        f"piece:{piece(board, move)}",
        f"from:{chess.square_name(move.from_square)}",
        f"to:{chess.square_name(move.to_square)}",
    )


class _Bucket:
    def __init__(self) -> None:
        self.losses: list[float] = []
        self.shares: dict[str, list[int]] = {}  # measure: [so many, out of]
        self.games: list[int] = []  # the accuracy of each game's moves

    def count(self, measure: str, hit: bool) -> None:
        share = self.shares.setdefault(measure, [0, 0])
        share[0] += hit
        share[1] += 1

    def merge(self, other: _Bucket) -> None:
        self.losses += other.losses
        self.games += other.games
        for name, (hits, total) in other.shares.items():
            share = self.shares.setdefault(name, [0, 0])
            share[0] += hits
            share[1] += total

    def result(self, games: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.games:
            out["accuracy"] = [round(statistics.fmean(self.games)), len(self.games)]
        elif self.losses:
            out["accuracy"] = [summary.accuracy(self.losses), len(self.losses)]
        if self.losses:
            out["lost"] = round(sum(self.losses) / games, 1)
        for name, (hits, total) in self.shares.items():
            out[name] = [round(100 * hits / total), hits, total]
        return out


def _control(game: chess.pgn.Game) -> tuple[float, float] | None:
    m = re.fullmatch(r"(\d+)(?:\+(\d+))?", game.headers.get("TimeControl", ""))
    return (float(m[1]), float(m[2] or 0)) if m else None


def _site(headers: chess.pgn.Headers) -> str:
    """The site the game says it is from, "" for any other."""
    named = headers.get("Site", "").lower()
    return ratings.CHESSCOM if "chess.com" in named else ratings.LICHESS if "lichess" in named else ""


def _pool(headers: chess.pgn.Headers) -> tuple[str, str]:
    """The site and the time class of the game's ratings: Lichess's when it doesn't say, and "" when it can't be told."""
    site = _site(headers) or ratings.LICHESS
    named = re.fullmatch(r"(?:Rated|Casual) (\w+) game", headers.get("Event", ""))  # as the site calls it
    if named and named[1].lower() in CLASSES:
        return site, named[1].lower()
    control = headers.get("TimeControl", "")
    kind = pgn.time_class(control).lower()
    if site == ratings.CHESSCOM and kind in ("rapid", "classical"):  # its rapid starts later and has no end
        start, increment = pgn.time_control(control)
        kind = "blitz" if start + 40 * increment < 600 else "rapid"
    return site, kind


@dataclass(frozen=True)
class _Like:
    """What a side of a game played like, by Maia-3 on Lichess's scale, and its real rating on the game's site."""

    low: int
    high: int
    real: int
    site: str
    kind: str

    def on(self, scale: str) -> tuple[float, float, float]:
        low, high = (ratings.near(r, ratings.LICHESS, scale, self.kind) for r in (self.low, self.high))
        return low, high, ratings.near(self.real, self.site, scale, self.kind)

    def width(self, scale: str) -> float:
        low, high, _ = self.on(scale)
        wide = max(NARROWEST, self.high - self.low)
        cut = self.low <= summary.ELO_GRID[0] or self.high >= summary.ELO_GRID[-1]
        return max(NARROWEST, high - low) * (max(1.0, CUT_OFF / wide) if cut else 1.0)


def _group(kind: str, scale: str) -> str:
    """The class of the site `scale` that games of `kind` count in."""
    if kind in ("correspondence", "daily"):
        return "daily" if scale == ratings.CHESSCOM else "correspondence"
    return ratings.pool(scale, kind) if kind else "other"


def _pooled(played: Sequence[_Like], scale: str) -> dict[str, Any]:
    games = [g.on(scale) for g in played]
    weights = [(SPREAD / g.width(scale)) ** 2 for g in played]
    middle = sum(w * (low + high) / 2 for w, (low, high, _) in zip(weights, games, strict=True))
    margin = SPREAD / 2 / math.sqrt(sum(weights))
    return {
        "like": [round(middle / sum(weights)), len(games), round(margin)],
        "rating": [round(statistics.fmean(real for _, _, real in games)), len(games)],
    }


def _clock(node: chess.pgn.ChildNode, control: tuple[float, float] | None) -> tuple[float, float] | None:
    """Seconds spent on the move and seconds there were for it, when the clocks say."""
    left = node.clock()
    if left is None or control is None:
        return None
    previous = node.parent.parent if isinstance(node.parent, chess.pgn.ChildNode) else None
    if isinstance(previous, chess.pgn.ChildNode):
        had, increment = previous.clock(), control[1]
    else:
        had, increment = control[0], 0.0
    if had is None:
        return None
    return max(0.0, had - left + increment), had


class _Class:
    """The games of a time class."""

    def __init__(self, kind: str) -> None:
        self.games = 0
        self.played: dict[str, list[tuple[str, _Like]]] = {s: [] for s in SIDES}  # with the month
        self.openings: dict[str, dict[str, list[int]]] = {"white": {}, "black": {}}  # [won, drawn, lost]
        self.results = {"white": [0, 0, 0], "black": [0, 0, 0]}
        self.thrown = 0  # games lost after winning
        self.apart: dict[str, list[float]] = {}  # by phase, what `standing.lost` takes
        self.buckets: dict[str, dict[str, _Bucket]] = {s: {} for s in SIDES}
        # Chess.com's class, as its rapid takes in Lichess's classical
        self.think = None if kind in ("", "correspondence", "daily") else THINK[ratings.pool(ratings.CHESSCOM, kind)]

    def _at(self, side: str, key: str) -> _Bucket:
        return self.buckets[side].setdefault(key, _Bucket())

    def merge(self, other: _Class) -> None:
        self.games += other.games
        self.thrown += other.thrown
        for key, sums in other.apart.items():
            self.apart[key] = [a + b for a, b in zip(self.apart.get(key, [0, 0, 0, 0]), sums, strict=True)]
        for side in SIDES:
            self.played[side] += other.played[side]
            for key, bucket in other.buckets[side].items():
                self._at(side, key).merge(bucket)
        for color in ("white", "black"):
            self.results[color] = [a + b for a, b in zip(self.results[color], other.results[color], strict=True)]
            for name, wdl in other.openings[color].items():
                mine = self.openings[color].get(name, [0, 0, 0])
                self.openings[color][name] = [a + b for a, b in zip(mine, wdl, strict=True)]

    def add(self, game: chess.pgn.Game, mine: chess.Color, like: dict[str, tuple[str, _Like]]) -> None:
        self.games += 1
        for side, one in like.items():
            self.played[side].append(one)
        book = summary.book_plies(game)
        control = _control(game)
        high, low = 0.0, 100.0  # White's best and worst expected score
        losses: dict[tuple[str, str], list[float]] = {}
        for node in game.mainline():
            white = summary._white_win(node)
            if white is not None:
                high, low = max(high, white), min(low, white)
            moved = self._move(node, mine, book, control)
            if moved:
                side, phase, loss = moved
                for key in ("all", phase):
                    losses.setdefault((side, key), []).append(loss)
        for (side, key), lost in losses.items():
            self._at(side, key).games.append(summary.accuracy(lost))
        for key in {k for _, k in losses} - {"all"}:
            yours, theirs = (sum(losses.get((side, key), ())) for side in SIDES)
            old, more = self.apart.get(key, [0, 0, 0, 0]), yours - theirs
            self.apart[key] = [a + b for a, b in zip(old, (1, more, more**2, theirs), strict=True)]
        points = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}.get(game.headers.get("Result", "*"))
        if points is None:
            return
        yours = points if mine else 1 - points
        outcome = {1.0: 0, 0.5: 1, 0.0: 2}[yours]
        color_name = chess.COLOR_NAMES[mine]
        self.results[color_name][outcome] += 1
        name = openings.find(game.board(), game.mainline_moves())[1]
        family = name.split(":")[0] if name else "Other"
        self.openings[color_name].setdefault(family, [0, 0, 0])[outcome] += 1
        for color in chess.COLORS:
            score = points if color else 1 - points
            if (high if color else 100 - low) >= WINNING:
                self._at(SIDES[color != mine], "all").count("conversion", score == 1)
                self.thrown += color == mine and score == 0

    def _move(
        self, node: chess.pgn.ChildNode, mine: chess.Color, book: int, control: tuple[float, float] | None
    ) -> tuple[str, str, float] | None:
        """The side, the phase's key and the loss of the move, when it is annotated."""
        info = moveinfo.read(node.comment)
        if "loss" not in info:
            return None
        board = node.parent.board()
        side = SIDES[board.turn != mine]
        phase = summary._phase(node, book)
        keys = _keys(board, node.move, phase)
        marks = node.nags
        clean = not marks & nags.BAD
        clock = _clock(node, control)
        timed: list[str] = []
        if clock and self.think:
            if phase == "middlegame":
                timed.append(f"think:{sum(clock[0] >= limit for limit in self.think)}")
            hurried = clock[1] < TROUBLE * control[0]
            self._at(side, "all").count("trouble", hurried)
            if hurried:
                timed.append("trouble")
        for key in (*keys, *timed):
            b = self._at(side, key)
            b.losses.append(info["loss"])
            b.count("errors", not clean)
            b.count("blunder", nags.BLUNDER in marks)
        moved = side, f"phase:{phase}", info["loss"]
        found = moveinfo.read_best(node.comment)
        if found is None or not all(board.is_legal(m) for m in found.good):
            return moved
        if not clean:
            known = [moveinfo.read(v.comment).get("p") for v in node.parent.variations if v.move in found.good]
            best = max((p for p in known if p is not None), default=None)
            if best is not None and "p" in info:
                for key in keys:
                    self._at(side, key).count("unexpected", info["p"] <= best)
        marked_good = bool(marks & GOOD_MARKS)
        hit = node.move in found.good
        results = {"good": marked_good} if found.good or marked_good else {}
        if found.good:
            previous = node.parent
            if isinstance(previous, chess.pgn.ChildNode) and previous.nags & {nags.MISTAKE, nags.BLUNDER}:
                results["punish"] = hit
            if found.only:
                results["only"] = hit
                if found.rare:
                    results["brilliant"] = hit
        for measure, won in results.items():
            missed = not won and found.good
            for key in _keys(board, found.good[0], phase) if missed else keys:
                self._at(side, key).count(measure, won)
        if found.good:
            self._choices(side, board, node.move, found.good, phase, clean)
        return moved

    def _choices(
        self, side: str, board: chess.Board, move: chess.Move, good: Sequence[chess.Move], phase: str, clean: bool
    ) -> None:
        def kinds(m: chess.Move) -> set[str]:
            return {k for k in _keys(board, m, phase) if k.startswith(KINDS)}

        had = [kinds(m) for m in good]
        offered = set().union(*had)
        played = kinds(move)
        for key in offered:
            family = key.split(":", 1)[0] + ":"
            if any(not k.startswith(family) or k != key for h in had for k in h if k.startswith(family)):
                self._at(side, key).count("chosen", move in good and key in played)
        legal = set().union(*(kinds(m) for m in board.legal_moves))
        for key in legal - offered:
            self._at(side, key).count("anyway", key in played)
            self._at(side, key).count("anyway_error", key in played and not clean)

    def _ratings(self, scale: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for side, played in self.played.items():
            periods: dict[str, list[_Like]] = {}
            for month, like in played:
                for period in ("all", month) if month else ("all",):
                    periods.setdefault(period, []).append(like)
            out[side] = {k: _pooled(v, scale) for k, v in periods.items()}
        return out

    def result(self, scale: str) -> dict[str, Any]:
        out: dict[str, Any] = {
            "games": self.games,
            "results": self.results,
            "thrown": self.thrown,
            "openings": self.openings,
            "ratings": self._ratings(scale),
            "think": self.think,
        }
        for side, found in self.buckets.items():
            out[side] = {k: b.result(self.games) for k, b in found.items()}
        out["verdicts"] = standing.verdicts(out["you"], out["them"], self.apart)
        out["stands_out"] = standing.stands_out(out)
        return out


class Stats:
    def __init__(self) -> None:
        self.games = 0
        self._sites: Counter[str] = Counter()
        self._classes: dict[str, _Class] = {}

    def add(self, game: chess.pgn.Game, mine: chess.Color) -> None:
        self.games += 1
        self._sites[_site(game.headers)] += 1
        site, kind = _pool(game.headers)
        date = re.match(r"\d{4}\.(?:0[1-9]|1[0-2])", game.headers.get("Date", ""))
        ranges: dict[str, tuple[int, int]] = {}
        for node in game.mainline():  # moves saved after the game's last one follow it
            ranges.update(summary.played_like(moveinfo.words(node.comment)))
        like = {}
        for side, who, color in (("you", "you", mine), ("them", "opponent", not mine)):
            real = game.headers.get("WhiteElo" if color else "BlackElo", "")
            if who in ranges and real.isdigit() and int(real):
                like[side] = (date[0] if date else "", _Like(*ranges[who], int(real), site, kind))
        self._classes.setdefault(kind, _Class(kind)).add(game, mine, like)

    def result(self) -> dict[str, Any]:
        """`{"games": n, "scale": the site of the ratings, "classes": {time class: …}}`, the class with the most games
        first. A class has `games`, `results` {colour: [won, drawn, lost]}, `thrown` (lost after winning), `openings`
        {colour: {opening: [won, drawn, lost]}}, `ratings` {"you": {"all" or month: {"like": [rating, games, margin],
        "rating": [rating, games]}}, "them": {…}}, `think` (its limits, in seconds), "you" and "them" {key: {measure:
        …}}, and `verdicts` and `stands_out` of `standing`. A share is `[percent, so many, out of]`; accuracy is
        `[value, games or moves]`."""
        scale = ratings.CHESSCOM if self._sites[ratings.CHESSCOM] > self._sites[ratings.LICHESS] else ratings.LICHESS
        groups: dict[str, _Class] = {}
        for kind, one in self._classes.items():
            name = _group(kind, scale)
            groups.setdefault(name, _Class(name if name != "other" else "")).merge(one)
        most = sorted(groups, key=lambda g: -groups[g].games)
        return {"games": self.games, "scale": scale, "classes": {g: groups[g].result(scale) for g in most}}


def _games(paths: Iterable[Path]) -> Iterator[chess.pgn.Game]:
    for path in paths:
        try:
            game = chess.pgn.read_game(io.StringIO(path.read_text(encoding="utf-8-sig")))
        except (OSError, UnicodeDecodeError, ValueError):
            log.exception("could not read %s", path)
            continue
        if game is not None:
            yield game


def of_folder(folder: Path, names: Sequence[str]) -> dict[str, Any]:
    """The statistics of the annotated games in `folder` that one of `names` played."""
    lower = {n.lower() for n in names}
    stats = Stats()
    for game in _games(pgnfiles.existing(folder).values()):
        white = game.headers.get("White", "").lower() in lower
        black = game.headers.get("Black", "").lower() in lower
        if white != black:
            stats.add(game, chess.WHITE if white else chess.BLACK)
    return stats.result()
