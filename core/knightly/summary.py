"""The two comments that tell a game as a whole: one on its last book move, about how you came into it, and one on its
last move, about how it went. They are plain text in the PGN, so any reader shows them; a line that has nothing to
say is left out.
"""

from __future__ import annotations

import logging
import statistics
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import chess
import chess.pgn

from . import http, likeness, measure, moveinfo, nags, openings, pgnfiles
from .history import REPERTOIRE_PLIES, History, ended, how, spent, started
from .model import Game
from .sources import chesscom, lichess

log = logging.getLogger(__name__)

BEFORE, AFTER, SEP = "Before the game:", moveinfo.AFTER, " • "

SESSION_GAP = 3600  # games closer together than this are one sitting
RECENT = 20
AHEAD = 65.0  # expected score from which a side has the advantage
SUSPECT_MIN_MOVES = 20
SUSPECT_PROBABILITY = 0.10
SUSPECT_LOSS = 2.0
FAST = 3.0
STEADY = 1.5  # seconds around the median that count as "the same time"


def _span(seconds: float) -> str:
    s = round(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600}h{s % 3600 // 60:02d}"
    return _count(s // 86400, "day")


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'s' if n != 1 else ''}"


def _times(n: int) -> str:
    return "once" if n == 1 else f"{n} times"


def _clock(seconds: float) -> str:
    s = round(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _outcome(game: Game) -> str:
    return {1.0: "win", 0.0: "loss"}.get(game.user_result(), "draw")


def _rating(game: Game, mine: bool) -> int:
    text = game.white_elo if game.user_is_white == mine else game.black_elo
    return int(text) if text.isdigit() else 0


def _opponent(game: Game) -> str:
    return game.black if game.user_is_white else game.white


def _file_accuracy(path: Path, white: bool) -> int | None:
    try:
        pg = pgnfiles.read(path)
    except (OSError, UnicodeDecodeError):
        return None
    if pg is None:
        return None
    infos = [(n.parent.turn(), moveinfo.read(n.comment)) for n in pgnfiles.played(pg)]
    return measure.accuracy([i["loss"] for side, i in infos if side == white and "loss" in i])


def book_plies(pg: chess.pgn.Game) -> int:
    return openings.find(pg.board(), [n.move for n in pgnfiles.played(pg)])[0]


def before(pg: chess.pgn.Game, game: Game, history: History) -> list[str]:
    earlier = history.before(game)
    lines = [
        _last_game(game, earlier),
        _session(game, earlier),
        _streak(earlier),
        _last_accuracy(earlier, history.folder),
        _ratings_apart(game),
        _met_before(game, earlier),
        _recent(earlier),
        _own_rating(game, earlier),
        *_opening(pg, game, history),
    ]
    return [line for line in lines if line]


def _last_game(game: Game, earlier: list[Game]) -> str:
    if not earlier:
        return ""
    last = earlier[-1]
    begin, over, ending = started(game), ended(last), how(last)
    said = f"a {_outcome(last)}" + (f" by {ending}" if ending else "")
    if begin and over and begin >= over:
        return f"{_span(begin - over)} after {said}."
    return f"The game before was {said}."


def _session(game: Game, earlier: list[Game]) -> str:
    begin = started(game)
    if not earlier or not begin:
        return ""
    number, at = 1, begin
    for g in reversed(earlier):
        if not ended(g) or not started(g) or at - ended(g) > SESSION_GAP:
            break
        number += 1
        at = started(g)
    if number > 1:
        return f"Game {number} of this session, {_span(begin - at)} in."
    over = ended(earlier[-1])
    return "First game after a break." if over and begin - over > SESSION_GAP else ""


def _streak(earlier: list[Game]) -> str:
    run = 0
    for g in reversed(earlier):
        if _outcome(g) != _outcome(earlier[-1]):
            break
        run += 1
    if run < 2:
        return ""
    plural = {"win": "wins", "loss": "losses", "draw": "draws"}[_outcome(earlier[-1])]
    return f"On a streak of {run} {plural}."


def _last_accuracy(earlier: list[Game], folder: Path | None) -> str:
    if not earlier or folder is None:
        return ""
    last = earlier[-1]
    path = pgnfiles.existing(folder).get(pgnfiles.key(last))
    accuracy = _file_accuracy(path, last.user_is_white) if path else None
    return "" if accuracy is None else f"Your accuracy in it: {accuracy}%."


def _ratings_apart(game: Game) -> str:
    mine, theirs = _rating(game, True), _rating(game, False)
    if not mine or not theirs:
        return ""
    if mine == theirs:
        return "Opponent rated as you."
    return f"Opponent rated {abs(theirs - mine)} {'above' if theirs > mine else 'below'} you."


def _met_before(game: Game, earlier: list[Game]) -> str:
    name = _opponent(game).lower()
    met = [g for g in earlier if _opponent(g).lower() == name]
    if not met:
        return ""
    r = [_outcome(g) for g in met]
    again = "Rematch of the game before" if met[-1] is earlier[-1] else f"Game {len(met) + 1} against them"
    return f"{again}: +{r.count('win')} ={r.count('draw')} −{r.count('loss')} so far."


def _recent(earlier: list[Game]) -> str:
    recent = earlier[-RECENT:]
    if len(recent) < 3:
        return ""
    white = sum(g.user_is_white for g in recent)
    parts = []
    for kind, label in (("win", "won"), ("draw", "drew"), ("loss", "lost")):
        these = [g for g in recent if _outcome(g) == kind]
        rated = [_rating(g, False) for g in these if _rating(g, False)]
        avg = f" (avg. opp. {round(statistics.fmean(rated))})" if rated else ""
        parts.append(f"{label} {len(these)}{avg}")
    return f"Last {len(recent)} games: {white} as White, {len(recent) - white} as Black; {', '.join(parts)}."


def _own_rating(game: Game, earlier: list[Game]) -> str:
    mine = _rating(game, True)
    same = [g for g in earlier if g.source == game.source and g.time_class == game.time_class and _rating(g, True)]
    if not mine or not same:
        return ""
    bits = [f"Your rating: {mine}"]
    month = [g for g in same if game.end_ts - g.end_ts <= 30 * 86400]
    if month:
        bits.append(f"{mine - _rating(month[0], True):+d} in the last 30 days")
    peak = max(_rating(g, True) for g in same)
    bits.append(f"{peak - mine} below your peak" if peak > mine else "at your peak")
    return f"{', '.join(bits)}."


def _opening(pg: chess.pgn.Game, game: Game, history: History) -> list[str]:
    moves = list(pg.mainline_moves())
    book, name = openings.find(pg.board(), moves)
    if not book:
        return []
    board = pg.board()
    for move in moves[:book]:
        board.push(move)
    seen = history.seen(board, game)
    if seen:
        score = round(100 * statistics.fmean(s.score for s in seen))
        had = f"You had this opening position {_times(len(seen))} before, scoring {score}%."
    else:
        had = "You never had this opening position before."
    return [f"Opening: {name}." if name else "", had]


def _move_name(node: chess.pgn.ChildNode) -> str:
    ply = node.ply()
    mark = nags.SYMBOL.get(nags.of(node.nags - {nags.ONLY}), "")
    return f"{(ply + 1) // 2}{'.' if ply % 2 else '...'} {node.san()}{mark}"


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
    g = _Played(pg, game)
    lines = [
        g.ending(),
        *g.quality(),
        g.phases(),
        g.advantage(),
        g.turning_point(),
        g.new_move(history),
        g.punished(),
        g.expected(),
        *g.times(),
        g.like(maia, elos),
        *g.suspicions(),
    ]
    return [line for line in lines if line]


class _Played:
    """An annotated game, and the lines that tell how it went ("" for one that has nothing to say)."""

    def __init__(self, pg: chess.pgn.Game, game: Game):
        self.pg, self.game = pg, game
        self.nodes = list(pg.mainline())
        self.me = game.user_is_white
        self.sides = (self.me, not self.me)
        self.who = {self.me: "You", not self.me: "Opponent"}
        self.moves = {c: [n for n in self.nodes if n.parent.turn() == c] for c in self.sides}
        self.lost = {n: moveinfo.read(n.comment).get("loss") for n in self.nodes}  # None: not annotated
        self.book = book_plies(pg)
        self.spent: dict[int, float] = {}  # by ply
        if game.clocks and len(game.clocks) == len(self.nodes) and game.clock_start:
            self.spent = dict(enumerate(spent(game), start=1))

    def _loss(self, node: chess.pgn.ChildNode, unknown: float = 0) -> float:
        lost = self.lost[node]
        return unknown if lost is None else lost

    def _after_book(self, color: chess.Color) -> list[chess.pgn.ChildNode]:
        return [n for n in self.moves[color] if n.ply() > self.book]

    def ending(self) -> str:
        game, ending = self.game, how(self.game)
        result = "Unfinished" if game.result == "*" else _outcome(game).capitalize()
        by = f" by {ending}" if ending else ""
        return f"{result}{by}, {(len(self.nodes) + 1) // 2} moves ({game.result})."

    def quality(self) -> list[str]:
        """Each side's accuracy and how many of its moves have each mark."""
        out = []
        for color in self.sides:
            bits = []
            accuracy = measure.accuracy([self.lost[n] for n in self.moves[color] if self.lost[n] is not None])
            if accuracy is not None:
                bits.append(f"{accuracy}% accuracy")
            marks = [nags.of(n.nags) for n in self.moves[color]]
            shown = [f"{marks.count(k)} {nags.SYMBOL[k]}" for k in (3, 7, 1, 5, 6, 2, 4) if k in marks]
            if shown:
                bits.append(", ".join(shown))
            if bits:
                out.append(f"{self.who[color]}: {'; '.join(bits)}.")
        return out

    def phases(self) -> str:
        phases: dict[str, list[float]] = {}
        for n in self.moves[self.me]:
            if self.lost[n] is not None:
                phases.setdefault(measure.phase(n, self.book), []).append(self.lost[n])
        if len(phases) < 2:
            return ""
        return f"Your accuracy by phase: {', '.join(f'{k} {measure.accuracy(v)}%' for k, v in phases.items())}."

    def advantage(self) -> str:
        leader, flips, best, best_at = None, 0, 0.0, None
        for n in self.nodes:
            white = measure.white_win(n)
            if white is None:
                continue
            now = chess.WHITE if white >= AHEAD else chess.BLACK if white <= 100 - AHEAD else None
            if now is not None:
                flips += leader is not None and now != leader
                leader = now
            mine = white if self.me else 100 - white
            if mine > best and not n.board().is_game_over():
                best, best_at = mine, n
        line = f"The advantage changed sides {_count(flips, 'time')}." if flips else ""
        if best_at is not None and best >= AHEAD:
            line += f" Your best: {best:.0f}% after {_move_name(best_at)}."
        return line.strip()

    def turning_point(self) -> str:
        worst = max(self.nodes, key=self._loss, default=None)
        if worst is None or self._loss(worst) < nags.MISTAKE_FROM:
            return ""
        return f"Turning point: {_move_name(worst)} (−{self._loss(worst):.0f}%)."

    def new_move(self, history: History) -> str:
        """The first move that you had not played before in a position you had."""
        board = self.pg.board()
        for n in self.nodes[:REPERTOIRE_PLIES]:
            if board.turn == self.me:
                seen = history.seen(board, self.game)
                if not seen:
                    break
                if all(s.move != n.move.uci() for s in seen):
                    return f"New in your repertoire: {_move_name(n)} (you had the position {_times(len(seen))})."
            board.push(n.move)
        return ""

    def punished(self) -> str:
        replies = [
            reply
            for n, reply in zip(self.nodes, self.nodes[1:], strict=False)
            if n.parent.turn() != self.me and self._loss(n) >= nags.MISTAKE_FROM
        ]
        if not replies:
            return ""
        taken = sum(self._loss(reply, unknown=100) < nags.INACCURACY for reply in replies)
        return f"The opponent erred badly {_count(len(replies), 'time')}; you punished {taken}."

    def expected(self) -> str:
        words = [moveinfo.words(n.comment) for n in self.moves[self.me]]
        expected = sum(" is expected from a player rated " in t for t in words)
        unexpected = sum(" you wouldn't expect from a player rated " in t for t in words)
        if not expected and not unexpected:
            return ""
        return f"Your mistakes for your rating: {expected} expected, {unexpected} unexpected."

    def times(self) -> list[str]:
        if not self.spent:
            return []
        game, mine = self.game, self.moves[self.me]
        used = []
        for color in self.sides:
            moves = self.moves[color]
            total = sum(self.spent[n.ply()] for n in moves)
            left = game.clocks[moves[-1].ply() - 1] if moves else game.clock_start
            used.append(f"{self.who[color].lower()} used {_clock(total)} (left {_clock(left)})")
        out = [f"Time: {', '.join(used)}."]
        bad = [n for n in mine if n.nags & nags.BAD]
        if bad:
            quick = sum(self.spent[n.ply()] < 5 for n in bad)
            low = sum(bool(game.low_on_time(n.ply() - 1)) for n in bad)
            out.append(f"Of your {len(bad)} mistakes, {quick} took under 5 s and {low} were played in time trouble.")
        if mine:
            longest = max(mine, key=lambda n: self.spent[n.ply()])
            lost, verdict = self.lost[longest], ""
            if lost is not None:
                verdict = " It was a good move." if lost < nags.INACCURACY else f" It lost {lost:.0f}%."
            time_ = _clock(self.spent[longest.ply()])
            out.append(f"Your longest think: {time_} on {_move_name(longest)}.{verdict}")
        return out

    def like(self, maia: Any, elos: dict[chess.Color, int]) -> str:
        """The ratings each side played like. The last move's comment gets what `likeness.played_like` needs."""
        ranges = {}
        for color in self.sides:
            found = likeness.elo_range(self._after_book(color), maia, elos[not color])
            if found:
                ranges[self.who[color].lower()] = found
        if not ranges:
            return ""
        last = self.pg.end()
        said, last.comment = likeness.say_like(last.comment, ranges, self.game.source, self.game.time_class)
        return said

    def suspicions(self) -> list[str]:
        texts = {color: suspicion(self._after_book(color), self.spent) for color in self.sides}
        return [f"{self.who[color]}: {text}." for color, text in texts.items() if text]


def account_status(game: Game, session: Any = None) -> str:
    """Whether the opponent's account is still there, as the site says it today. Empty when it can't be told."""
    name = _opponent(game)
    where = game.source if game.source != "pgn" else game.url
    site = lichess if "lichess" in where else chesscom if "chess" in where and "com" in where else None
    if not name or site is None:
        return ""
    try:
        said = site.account_status(name, session or http.session())
    except Exception:
        log.warning("could not look up the opponent's account", exc_info=True)
        return ""
    return f"The opponent's account {said} (checked {time.strftime('%Y-%m-%d')})."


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
