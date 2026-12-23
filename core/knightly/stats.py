"""Your moves against your opponents', over all your annotated games, in total and by phase, piece and square; the ratings you and they play like, by time class and month; and your results, by colour and by opening.

- accuracy: Lichess's, of the moves' losses.
- `good`, `only`, `brilliant`: how many of the positions that offered a !!/□/!/!? move, a single move, or a single move
  Maia-3 gives under 10 %, were met with it. `creative`: of the positions with a ! move Maia-3 gives under 10 % at the
  mover's rating, the share where such a move was played. `punish`, `critical`: of the positions right after a ? or ??,
  and of those with one or two ! moves, the share where a ! move was played.
- by piece, origin and destination: `chosen`, of the positions with a ! move of that kind and another of another kind,
  the share where a ! move of that kind was played; `anyway` and `anyway_error`, of the positions with ! moves, none of
  that kind though one could be played, the share where it was played at all and where it was played as a ?!, ? or ??.
- `dubious`, `mistake`, `blunder`, `errors`: the share of the moves marked so.
- `unexpected`: of the ?!, ? and ??, the share where Maia-3 finds a good move at least as likely at the mover's rating,
  as the comment on the card says.
- `like`: the rating whose players' moves these resemble, by Maia-3: the games' estimates (see `summary.elo_range`)
  pooled, the narrower counting more. `rating`: the mean real rating in the same games. Both on the scale of `scale`,
  the site most of the games come from, and by its time classes.
- time, by the clocks; `conversion` and `resilience`: of the games where a side was winning (80 %) or losing (20 %),
  those it won or did not lose.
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

from . import moveinfo, nags, openings, pgnfiles, ratings, summary
from .sources import pgn

log = logging.getLogger(__name__)

SIDES = ("you", "them")
GOOD_MARKS = frozenset({nags.GOOD, nags.BRILLIANT, nags.ONLY, nags.INTERESTING})
ERRORS = {nags.DUBIOUS: "dubious", nags.MISTAKE: "mistake", nags.BLUNDER: "blunder"}
KINDS = ("piece:", "from:", "to:")
CRITICAL = 2  # ! moves, at most, in a critical position
WINNING = 80.0
FAST = 5.0  # seconds
TROUBLE = 0.10  # of the starting clock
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
        self.times: dict[str, list[float]] = {}  # measure: [seconds, moves]

    def count(self, measure: str, hit: bool) -> None:
        share = self.shares.setdefault(measure, [0, 0])
        share[0] += hit
        share[1] += 1

    def time(self, measure: str, seconds: float) -> None:
        t = self.times.setdefault(measure, [0.0, 0])
        t[0] += seconds
        t[1] += 1

    def result(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.losses:
            out["accuracy"] = [summary.accuracy(self.losses), len(self.losses)]
        for name, (hits, total) in self.shares.items():
            out[name] = [round(100 * hits / total), hits, total]
        for name, (seconds, moves) in self.times.items():
            out[name] = [round(seconds / moves, 1), int(moves)]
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

    def group(self, scale: str) -> str:
        """The class these ratings are in on the site `scale`."""
        if self.kind in ("correspondence", "daily"):
            return "daily" if scale == ratings.CHESSCOM else "correspondence"
        return ratings.pool(scale, self.kind) if self.kind else "other"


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


class Stats:
    def __init__(self) -> None:
        self.games = 0
        self._sites: Counter[str] = Counter()
        self._played: dict[str, list[tuple[str, _Like]]] = {s: [] for s in SIDES}  # with the month
        self._openings: dict[str, dict[str, list[int]]] = {"white": {}, "black": {}}  # [won, drawn, lost]
        self._results = {"white": [0, 0, 0], "black": [0, 0, 0]}
        self._buckets: dict[str, dict[str, _Bucket]] = {s: {} for s in SIDES}

    def _at(self, side: str, key: str) -> _Bucket:
        return self._buckets[side].setdefault(key, _Bucket())

    def add(self, game: chess.pgn.Game, mine: chess.Color) -> None:
        self.games += 1
        book = summary.book_plies(game)
        control = _control(game)
        high, low = 0.0, 100.0  # White's best and worst expected score
        for node in game.mainline():
            white = summary._white_win(node)
            if white is not None:
                high, low = max(high, white), min(low, white)
            self._move(node, mine, book, control)
        self._like(game, mine)
        points = {"1-0": 1.0, "0-1": 0.0, "1/2-1/2": 0.5}.get(game.headers.get("Result", "*"))
        if points is None:
            return
        yours = points if mine else 1 - points
        outcome = {1.0: 0, 0.5: 1, 0.0: 2}[yours]
        color_name = chess.COLOR_NAMES[mine]
        self._results[color_name][outcome] += 1
        name = openings.find(game.board(), game.mainline_moves())[1]
        family = name.split(":")[0] if name else "Other"
        self._openings[color_name].setdefault(family, [0, 0, 0])[outcome] += 1
        for color in chess.COLORS:
            bucket = self._at(SIDES[color != mine], "all")
            score = points if color else 1 - points
            best, worst = (high, low) if color else (100 - low, 100 - high)
            if best >= WINNING:
                bucket.count("conversion", score == 1)
            if worst <= 100 - WINNING:
                bucket.count("resilience", score > 0)

    def _like(self, game: chess.pgn.Game, mine: chess.Color) -> None:
        date = re.match(r"\d{4}\.(?:0[1-9]|1[0-2])", game.headers.get("Date", ""))
        ranges: dict[str, tuple[int, int]] = {}
        for node in game.mainline():  # moves saved after the game's last one follow it
            ranges.update(summary.played_like(moveinfo.words(node.comment)))
        site, kind = _pool(game.headers)
        self._sites[_site(game.headers)] += 1
        for side, who, color in (("you", "you", mine), ("them", "opponent", not mine)):
            real = game.headers.get("WhiteElo" if color else "BlackElo", "")
            if who not in ranges or not real.isdigit() or not int(real):
                continue
            like = _Like(*ranges[who], int(real), site, kind)
            self._played[side].append((date[0] if date else "", like))

    def _move(self, node: chess.pgn.ChildNode, mine: chess.Color, book: int, control: tuple[float, float] | None):
        info = moveinfo.read(node.comment)
        if "loss" not in info:
            return
        board = node.parent.board()
        side = SIDES[board.turn != mine]
        phase = summary._phase(node, book)
        keys = _keys(board, node.move, phase)
        marks = node.nags
        clean = not marks & nags.BAD
        clock = _clock(node, control)
        for key in keys:
            b = self._at(side, key)
            b.losses.append(info["loss"])
            b.count("errors", not clean)
            for nag, name in ERRORS.items():
                b.count(name, nag in marks)
            if clock:
                b.time("time", clock[0])
                b.time("time_bad" if not clean else "time_fine", clock[0])
                if not clean:
                    b.count("fast_errors", clock[0] < FAST)
                    b.count("trouble_errors", clock[1] < TROUBLE * control[0])
        found = moveinfo.read_best(node.comment)
        if found is None or not all(board.is_legal(m) for m in found.good):
            return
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
            if len(found.good) <= CRITICAL:
                results["critical"] = hit
            previous = node.parent
            if isinstance(previous, chess.pgn.ChildNode) and previous.nags & {nags.MISTAKE, nags.BLUNDER}:
                results["punish"] = hit
            if found.only:
                results["only"] = hit
                if found.rare:
                    results["brilliant"] = hit
            if found.rare:
                results["creative"] = hit and info.get("p", 0.0) < nags.RARE
        for measure, won in results.items():
            missed = not won and found.good
            for key in _keys(board, found.good[0], phase) if missed else keys:
                self._at(side, key).count(measure, won)
        if found.good:
            self._choices(side, board, node.move, found.good, phase, clean)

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

    def _ratings(self, scale: str) -> dict[str, dict[str, dict[str, Any]]]:
        groups: dict[str, dict[str, dict[str, list[_Like]]]] = {}
        for side, played in self._played.items():
            for month, like in played:
                periods = groups.setdefault(like.group(scale), {s: {} for s in SIDES})[side]
                for period in ("all", month) if month else ("all",):
                    periods.setdefault(period, []).append(like)
        most = sorted(groups, key=lambda g: -max(len(p.get("all", ())) for p in groups[g].values()))
        return {g: {s: {k: _pooled(v, scale) for k, v in p.items()} for s, p in groups[g].items()} for g in most}

    def result(self) -> dict[str, Any]:
        """`{"games": n, "you": {key: {measure: [...]}}, "them": {…}, "results": {colour: [won, drawn, lost]},
        "openings": {colour: {opening: [won, drawn, lost]}}, "scale": the site of the ratings, "ratings": {time class:
        {"you": {"all" or month: {"like": [rating, games, margin], "rating": [rating, games]}}, "them": {…}}}}`, the
        class with the most games first. A share is `[percent, so many, out of]`; accuracy is `[value, moves]` and a
        time `[seconds per move, moves]`."""
        scale = ratings.CHESSCOM if self._sites[ratings.CHESSCOM] > self._sites[ratings.LICHESS] else ratings.LICHESS
        sides = {s: {k: b.result() for k, b in found.items()} for s, found in self._buckets.items()}
        return {
            "games": self.games,
            "scale": scale,
            "ratings": self._ratings(scale),
            "results": self._results,
            "openings": self._openings,
            **sides,
        }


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
