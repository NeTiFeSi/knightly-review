"""The two comments that tell a game as a whole: one on its last book move, about how you came into it, and one on its
last move, about how it went. They are plain text in the PGN, so any reader shows them; a line that has nothing to
say is left out.
"""

from __future__ import annotations

import io
import logging
import math
import re
import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import chess
import chess.pgn

from . import http, moveinfo, nags, openings, pgnfiles, ratings
from .model import Game
from .winpct import Eval

log = logging.getLogger(__name__)

BEFORE, AFTER, SEP = "Before the game:", moveinfo.AFTER, " • "

REPERTOIRE_PLIES = 40
SESSION_GAP = 3600  # games closer together than this are one sitting
RECENT = 20
AHEAD = 65.0  # expected score from which a side has the advantage
ELO_GRID = range(800, 2601, 200)
ELO_MIN_MOVES = 10
LIKE = "Played (Maia-3, Lichess ratings):"
_SITES = {ratings.CHESSCOM: "Chess.com"}  # any other game reads on Lichess's scale
_LIKE_ONE = re.compile(r"(you|opponent) like (\d+)–(\d+)")
_RAW = re.compile(r"\s*\[%like([^\]]*)\]")
_RAW_ONE = re.compile(r"(you|opponent)=(\d+)-(\d+)")
_LIKE = re.compile(re.escape(LIKE) + r"(?:,? (?:you|opponent) like \d+–\d+)+")
SUSPECT_MIN_MOVES = 20
SUSPECT_PROBABILITY = 0.10
SUSPECT_LOSS = 2.0
FAST = 3.0
STEADY = 1.5  # seconds around the median that count as "the same time"


@dataclass(frozen=True)
class Seen:
    """A position of an earlier game, and the move played there."""

    end_ts: int
    key: str
    move: str
    score: float


class History:
    """Your other games, as the summaries look at them. Built once for a run."""

    def __init__(self, games: Sequence[Game], folder: Path | None = None):
        real = [g for g in games if g.result != "*"]
        self.games = sorted(real, key=lambda g: g.end_ts)
        self.folder = folder
        self.positions: dict[str, list[Seen]] = {}
        for g in self.games:
            board, here = chess.Board(), set()
            for uci in g.moves[:REPERTOIRE_PLIES]:
                epd = board.epd()
                if epd not in here:
                    here.add(epd)
                    self.positions.setdefault(epd, []).append(Seen(g.end_ts, g.key, uci, g.user_result()))
                try:
                    board.push_uci(uci)
                except ValueError:
                    break

    def before(self, game: Game) -> list[Game]:
        return [g for g in self.games if g.end_ts < game.end_ts and g.key != game.key]

    def seen(self, board: chess.Board, game: Game) -> list[Seen]:
        return [s for s in self.positions.get(board.epd(), []) if s.end_ts < game.end_ts and s.key != game.key]


def started(game: Game) -> int:
    """When the game began, or 0 when nothing says."""
    if game.start_ts:
        return game.start_ts
    if game.clocks and game.clock_start and game.end_ts and game.source != "pgn":
        return int(game.end_ts - sum(_spent(game.clocks, game.clock_start, game.clock_increment)))
    return 0


def ended(game: Game) -> int:
    if game.source == "pgn":  # a PGN says when the game began
        if not game.start_ts:
            return 0
        used = sum(_spent(game.clocks, game.clock_start, game.clock_increment)) if game.clocks else 0
        return int(game.start_ts + used)
    return game.end_ts


def _spent(clocks: Sequence[float], start: float, increment: float) -> list[float]:
    out = []
    for ply, left in enumerate(clocks):
        had = clocks[ply - 2] if ply >= 2 else start
        out.append(max(0.0, had - left + (increment if ply >= 2 else 0)))
    return out


def _span(seconds: float) -> str:
    s = round(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600}h{s % 3600 // 60:02d}"
    days = s // 86400
    return f"{days} day{'s' if days != 1 else ''}"


def _clock(seconds: float) -> str:
    s = round(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _outcome(game: Game) -> str:
    return {1.0: "win", 0.0: "loss"}.get(game.user_result(), "draw")


_HOW = {
    "mate": "checkmate",
    "resign": "resignation",
    "outoftime": "time",
    "timeout": "abandonment",
    "stalemate": "stalemate",
}


def how(game: Game) -> str:
    """How the game ended, as far as known: "resignation", "time", …"""
    text = game.termination.strip()
    if text in _HOW:
        return _HOW[text]
    m = re.search(r"(?:won by|drawn by) (.+)$", text, re.IGNORECASE)
    if m:
        return m[1].rstrip(".").lower()
    if "time forfeit" in text.lower():
        return "time"
    board = chess.Board()
    try:
        for uci in game.moves:
            board.push_uci(uci)
    except ValueError:
        return ""
    if board.is_checkmate():
        return "checkmate"
    return "stalemate" if board.is_stalemate() else ""


def _rating(game: Game, mine: bool) -> int:
    text = game.white_elo if game.user_is_white == mine else game.black_elo
    return int(text) if text.isdigit() else 0


def _opponent(game: Game) -> str:
    return game.black if game.user_is_white else game.white


def accuracy(losses: Sequence[float]) -> int | None:
    """Lichess's accuracy of a move from the expected score it lost, averaged as the mean of the arithmetic and the
    harmonic mean, so that one blunder counts."""
    if not losses:
        return None
    each = [min(100.0, max(1.0, 103.1668 * math.exp(-0.04354 * x) - 3.1669)) for x in losses]
    return round((statistics.fmean(each) + statistics.harmonic_mean(each)) / 2)


def _file_accuracy(path: Path, white: bool) -> int | None:
    try:
        pg = chess.pgn.read_game(io.StringIO(path.read_text(encoding="utf-8-sig")))
    except (OSError, UnicodeDecodeError):
        return None
    if pg is None:
        return None
    infos = [(n.parent.turn(), moveinfo.read(n.comment)) for n in pgnfiles.played(pg)]
    return accuracy([i["loss"] for side, i in infos if side == white and "loss" in i])


def book_plies(pg: chess.pgn.Game) -> int:
    return openings.find(pg.board(), [n.move for n in pgnfiles.played(pg)])[0]


def before(pg: chess.pgn.Game, game: Game, history: History) -> list[str]:
    out: list[str] = []
    earlier = history.before(game)
    begin = started(game)
    if earlier:
        last = earlier[-1]
        over = ended(last)
        ending = how(last)
        said = f"a {_outcome(last)}" + (f" by {ending}" if ending else "")
        if begin and over and begin >= over:
            out.append(f"{_span(begin - over)} after {said}.")
        else:
            out.append(f"The game before was {said}.")
        if begin:
            sitting, at = [game], begin
            for g in reversed(earlier):
                if not ended(g) or not started(g) or at - ended(g) > SESSION_GAP:
                    break
                sitting.append(g)
                at = started(g)
            if len(sitting) > 1:
                out.append(f"Game {len(sitting)} of this session, {_span(begin - at)} in.")
            elif over and begin - over > SESSION_GAP:
                out.append("First game after a break.")
        run = 0
        for g in reversed(earlier):
            if _outcome(g) != _outcome(last):
                break
            run += 1
        if run >= 2:
            plural = {"win": "wins", "loss": "losses", "draw": "draws"}[_outcome(last)]
            out.append(f"On a streak of {run} {plural}.")
        if history.folder is not None:
            path = pgnfiles.existing(history.folder).get(pgnfiles.key(last))
            acc = _file_accuracy(path, last.user_is_white) if path else None
            if acc is not None:
                out.append(f"Your accuracy in it: {acc}%.")
    mine, theirs = _rating(game, True), _rating(game, False)
    if mine and theirs:
        d = theirs - mine
        out.append(f"Opponent rated {abs(d)} {'above' if d > 0 else 'below'} you." if d else "Opponent rated as you.")
    name = _opponent(game).lower()
    met = [g for g in earlier if _opponent(g).lower() == name]
    if met:
        r = [_outcome(g) for g in met]
        again = "Rematch of the game before" if met[-1] is earlier[-1] else f"Game {len(met) + 1} against them"
        out.append(f"{again}: +{r.count('win')} ={r.count('draw')} −{r.count('loss')} so far.")
    recent = earlier[-RECENT:]
    if len(recent) >= 3:
        white = sum(g.user_is_white for g in recent)
        parts = []
        for kind, label in (("win", "won"), ("draw", "drew"), ("loss", "lost")):
            these = [g for g in recent if _outcome(g) == kind]
            rated = [_rating(g, False) for g in these if _rating(g, False)]
            avg = f" (avg. opp. {round(statistics.fmean(rated))})" if rated else ""
            parts.append(f"{label} {len(these)}{avg}")
        out.append(f"Last {len(recent)} games: {white} as White, {len(recent) - white} as Black; {', '.join(parts)}.")
    same = [g for g in earlier if g.source == game.source and g.time_class == game.time_class and _rating(g, True)]
    if mine and same:
        month = [g for g in same if game.end_ts - g.end_ts <= 30 * 86400]
        bits = []
        if month:
            bits.append(f"{mine - _rating(month[0], True):+d} in the last 30 days")
        peak = max(_rating(g, True) for g in same)
        bits.append(f"{peak - mine} below your peak" if peak > mine else "at your peak")
        out.append(f"Your rating: {mine}, {', '.join(bits)}.")
    book, name = openings.find(pg.board(), pg.mainline_moves())
    if book:
        if name:
            out.append(f"Opening: {name}.")
        board = pg.board()
        for move in list(pg.mainline_moves())[:book]:
            board.push(move)
        seen = history.seen(board, game)
        if seen:
            score = round(100 * statistics.fmean(s.score for s in seen))
            times = "once" if len(seen) == 1 else f"{len(seen)} times"
            out.append(f"You had this opening position {times} before, scoring {score}%.")
        else:
            out.append("You never had this opening position before.")
    return out


def _move_name(node: chess.pgn.ChildNode) -> str:
    ply = node.ply()
    nag = next((nags.SYMBOL[n] for n in node.nags if n in nags.SYMBOL and n != nags.ONLY), "")
    return f"{(ply + 1) // 2}{'.' if ply % 2 else '...'} {node.san()}{nag}"


def _phase(node: chess.pgn.ChildNode, book: int, board: chess.Board | None = None) -> str:
    """`board`: the position the move was played in, when it is known: finding it replays the game."""
    if node.ply() <= max(book, 16):
        return "opening"
    board = board or node.parent.board()
    pieces = chess.popcount(board.occupied & ~board.pawns & ~board.kings)
    return "endgame" if pieces <= 6 else "middlegame"


def _white_win(node: chess.pgn.ChildNode) -> float | None:
    score = node.eval()
    if score is None:
        board = node.board()
        if board.is_checkmate():
            return 0.0 if board.turn else 100.0
        return 50.0 if board.is_game_over() else None
    return Eval.of(score).win(chess.WHITE)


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
    whole, acc, low, high = sum(dense), 0.0, fine[0], fine[-1]
    found_low = False
    for r, w in zip(fine, dense, strict=True):
        acc += w
        if not found_low and acc >= 0.1 * whole:
            low, found_low = r, True
        if acc >= 0.9 * whole:
            high = r
            break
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


def suspicion(nodes: Sequence[chess.pgn.ChildNode], spent: dict[int, float]) -> str:
    """How many of a player's moves were both strong and unlikely for their rating, and how those were timed. No
    verdict: short or forcing games and memorised lines look the same."""
    free = [n for n in nodes if n.parent.board().legal_moves.count() > 1]
    if len(free) < SUSPECT_MIN_MOVES:
        return ""
    odd = []
    for n in free:
        info = moveinfo.read(n.comment)
        if "p" in info and info["p"] < SUSPECT_PROBABILITY and info.get("loss", 100) <= SUSPECT_LOSS:
            odd.append(n)
    text = f"{len(odd)} of {len(free)} moves strong and unlikely for the rating ({round(100 * len(odd) / len(free))}%)"
    times = [spent[n.ply()] for n in odd if n.ply() in spent]
    if times:
        mid = statistics.median(times)
        fast = sum(t < FAST for t in times)
        steady = sum(abs(t - mid) <= STEADY for t in times)
        text += f"; median {mid:.0f} s on them, {fast} under {FAST:.0f} s"
        if len(times) >= 3:
            text += f", {steady} of {len(times)} within {STEADY:g} s of the median"
        usual = [spent[n.ply()] for n in free if n not in odd and n.ply() in spent]
        if usual:
            text += f" (other moves: median {statistics.median(usual):.0f} s)"
    return text


def after(pg: chess.pgn.Game, game: Game, history: History, maia: Any, elos: dict[chess.Color, int]) -> list[str]:
    nodes = list(pg.mainline())
    me = game.user_is_white
    who = {me: "You", not me: "Opponent"}
    info = {n.ply(): moveinfo.read(n.comment) for n in nodes}
    side = {c: [n for n in nodes if n.parent.turn() == c] for c in (chess.WHITE, chess.BLACK)}
    out: list[str] = []

    ending = how(game)
    result = {"win": "Win", "loss": "Loss", "draw": "Draw"}[_outcome(game)] if game.result != "*" else "Unfinished"
    moves = (len(nodes) + 1) // 2
    out.append(f"{result}{f' by {ending}' if ending else ''}, {moves} moves ({game.result}).")

    for color in (me, not me):
        bits = []
        acc = accuracy([info[n.ply()]["loss"] for n in side[color] if "loss" in info[n.ply()]])
        if acc is not None:
            bits.append(f"{acc}% accuracy")
        marks = [next((x for x in n.nags if x in nags.SYMBOL), 0) for n in side[color]]
        shown = [f"{marks.count(k)} {nags.SYMBOL[k]}" for k in (3, 7, 1, 5, 6, 2, 4) if marks.count(k)]
        if shown:
            bits.append(", ".join(shown))
        if bits:
            out.append(f"{who[color]}: {'; '.join(bits)}.")

    book = book_plies(pg)
    phases: dict[str, list[float]] = {}
    for n in side[me]:
        if "loss" in info[n.ply()]:
            phases.setdefault(_phase(n, book), []).append(info[n.ply()]["loss"])
    if len(phases) > 1:
        out.append("Your accuracy by phase: " + ", ".join(f"{k} {accuracy(v)}%" for k, v in phases.items()) + ".")

    leader, flips, best, best_at = None, 0, 0.0, None
    for n in nodes:
        w = _white_win(n)
        if w is None:
            continue
        now = chess.WHITE if w >= AHEAD else chess.BLACK if w <= 100 - AHEAD else None
        if now is not None:
            flips += leader is not None and now != leader
            leader = now
        mine = w if me else 100 - w
        if mine > best and not n.board().is_game_over():
            best, best_at = mine, n
    line = f"The advantage changed sides {flips} time{'s' if flips != 1 else ''}." if flips else ""
    if best_at is not None and best >= AHEAD:
        line += f" Your best: {best:.0f}% after {_move_name(best_at)}."
    if line:
        out.append(line.strip())

    worst = max(nodes, key=lambda n: info[n.ply()].get("loss", 0), default=None)
    if worst is not None and info[worst.ply()].get("loss", 0) >= nags.MISTAKE_FROM:
        out.append(f"Turning point: {_move_name(worst)} (−{info[worst.ply()]['loss']:.0f}%).")

    board = pg.board()
    for n in nodes[:REPERTOIRE_PLIES]:
        if board.turn == me:
            seen = history.seen(board, game)
            if not seen:
                break
            if all(s.move != n.move.uci() for s in seen):
                times = "once" if len(seen) == 1 else f"{len(seen)} times"
                out.append(f"New in your repertoire: {_move_name(n)} (you had the position {times}).")
                break
        board.push(n.move)

    offered = taken = 0
    for i, n in enumerate(nodes[:-1]):
        if n.parent.turn() != me and info[n.ply()].get("loss", 0) >= nags.MISTAKE_FROM:
            offered += 1
            taken += info[nodes[i + 1].ply()].get("loss", 100) < nags.INACCURACY
    if offered:
        out.append(f"The opponent erred badly {offered} time{'s' if offered != 1 else ''}; you punished {taken}.")

    words = [moveinfo.words(n.comment) for n in side[me]]
    expected = sum(" is expected from a player rated " in t for t in words)
    unexpected = sum(" you wouldn't expect from a player rated " in t for t in words)
    if expected or unexpected:
        out.append(f"Your mistakes for your rating: {expected} expected, {unexpected} unexpected.")

    spent: dict[int, float] = {}
    if game.clocks and len(game.clocks) == len(nodes) and game.clock_start:
        spent = dict(enumerate(_spent(game.clocks, game.clock_start, game.clock_increment), start=1))
        used = {c: sum(spent[n.ply()] for n in side[c]) for c in side}
        left = {c: game.clocks[side[c][-1].ply() - 1] if side[c] else game.clock_start for c in side}
        out.append(
            "Time: "
            + ", ".join(f"{who[c].lower()} used {_clock(used[c])} (left {_clock(left[c])})" for c in (me, not me))
            + "."
        )
        bad = [n for n in side[me] if n.nags & set(nags.BAD)]
        quick = sum(spent[n.ply()] < 5 for n in bad)
        low = sum(bool(game.low_on_time(n.ply() - 1)) for n in bad)
        if bad:
            out.append(f"Of your {len(bad)} mistakes, {quick} took under 5 s and {low} were played in time trouble.")
        if side[me]:
            longest = max(side[me], key=lambda n: spent[n.ply()])
            lost = info[longest.ply()].get("loss")
            verdict = (
                "" if lost is None else " It was a good move." if lost < nags.INACCURACY else f" It lost {lost:.0f}%."
            )
            out.append(f"Your longest think: {_clock(spent[longest.ply()])} on {_move_name(longest)}.{verdict}")

    ranges = {}
    for color in (me, not me):
        found = elo_range([n for n in side[color] if n.ply() > book], maia, elos[not color])
        if found:
            ranges[who[color].lower()] = found
    if ranges:
        last = pg.end()
        said, last.comment = say_like(last.comment, ranges, game.source, game.time_class)
        out.append(said)

    for color in (me, not me):
        text = suspicion([n for n in side[color] if n.ply() > book], spent)
        if text:
            out.append(f"{who[color]}: {text}.")
    return out


def account_status(game: Game, session: Any = None) -> str:
    """Whether the opponent's account is still there, as the site says it today. Empty when it can't be told."""
    name = _opponent(game)
    where = game.source if game.source != "pgn" else game.url
    if not name:
        return ""
    s = session or http.session()
    today = time.strftime("%Y-%m-%d")
    try:
        if "lichess" in where:
            r = http.get(s, f"https://lichess.org/api/user/{quote(name)}", retries=0, timeout=10)
            if r.status_code == 404:
                said = "no longer exists on Lichess"
            else:
                r.raise_for_status()
                d = r.json()
                if d.get("tosViolation"):
                    said = "is marked by Lichess for violating its terms of service"
                elif d.get("disabled"):
                    said = "is closed on Lichess"
                else:
                    said = "is active on Lichess"
        elif "chess" in where and "com" in where:
            r = http.get(s, f"https://api.chess.com/pub/player/{quote(name.lower())}", retries=0, timeout=10)
            if r.status_code in (404, 410):
                said = "no longer exists on Chess.com"
            else:
                r.raise_for_status()
                status = str(r.json().get("status", ""))
                if status == "closed:fair_play_violations":
                    said = "was closed by Chess.com for fair play violations"
                elif status.startswith("closed"):
                    said = "is closed on Chess.com"
                else:
                    said = "is active on Chess.com"
        else:
            return ""
    except Exception:
        log.warning("could not look up the opponent's account", exc_info=True)
        return ""
    return f"The opponent's account {said} (checked {today})."


def add(
    pg: chess.pgn.Game,
    game: Game,
    history: History,
    maia: Any,
    elos: dict[chess.Color, int],
    account: Callable[[Game], str] = lambda g: "",
) -> None:
    """Put the two comments on the annotated `pg`."""
    nodes = list(pg.mainline())
    if not nodes:
        return
    first = before(pg, game, history)
    if first:
        book = book_plies(pg)
        _append(nodes[book - 1] if book else pg, BEFORE, first)
    last = after(pg, game, history, maia, elos)
    status = account(game)
    if status:
        last.append(status)
    _append(nodes[-1], AFTER, last)


def _append(node: chess.pgn.GameNode, title: str, items: Sequence[str]) -> None:
    text = f"{title} {SEP.join(items)}"
    words = moveinfo.words(node.comment)
    node.comment = moveinfo.with_text(node.comment, f"{words} {text}".strip())
