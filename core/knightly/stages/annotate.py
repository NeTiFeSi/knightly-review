"""Stage 2, annotate: how good each move the games played was.

Input: the games (stage 1), newest first. Each game is annotated whole, both sides' moves, from its last position
back to its first (`annotate_game`). Each position gets the annotation's search (`Analyser.annotate`: its two best
lines, stopped by the rule of engine/stopping.py). The move played there gets its line from that search when it is
one of the two lines, else from the position it leads to (that position's best line is the move's value), which
was searched just before; when the loss that gives sits near a grade threshold, both searches go a little deeper.
A position with a single legal move is not searched: it takes the value of the position after it.

Output, per position and side (`annotations` table): the best line and the line of each move played there, from
which each played move's loss follows (how far its win rate falls below the best move's, engine WDL). The
searches are cached, so another run, another game reaching the same position, or another stage gets them for free.

With `study.compare_others`, the moves of other players (accounts marked "other") are annotated too, once all
of yours are, stored under their own side code (`THEIRS`) so they never mix with yours: the statistics page
compares them with you.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import chess

from .. import stats
from ..cache import fen_key
from ..config import Config
from ..engine import stopping
from ..engine.analyse import terminal
from ..model import Game, Line, Score
from ..progress import Tracker
from ..select import game_nags

# The side codes of the annotations table: your moves (also True), your opponents' (also False), other players'.
MINE, OPPONENTS, THEIRS = 1, 0, 2


@dataclass(eq=False)
class Unit:
    """One position at one ply, as seen from one side: the moves that side played from it."""

    pos: stats.Pos
    mine: bool
    board: chess.Board
    played: dict[str, stats.MoveStat]
    scan: tuple[Line, dict[str, Line]] | None = None  # the scan: the best line, and the line of each played move

    def losses(self) -> dict[str, float]:
        """Loss of each played move against the best move, from the scan."""
        if self.scan is None:
            return {}
        best, lines = self.scan
        white = self.board.turn == chess.WHITE
        top = best.score.win_pct(white)
        return {m: max(0.0, top - line.score.win_pct(white)) for m, line in lines.items()}

    def loss(self) -> float:
        """The loss of the worst move played here."""
        return max(self.losses().values(), default=0.0)

    def missed_mates(self, moves: int) -> set[str]:
        """The played moves that miss the scan's forced mate in `moves` moves or fewer (keeping no mate)."""
        if self.scan is None or moves <= 0:
            return set()
        best, lines = self.scan
        sign = 1 if self.board.turn == chess.WHITE else -1
        mate = best.score.mate
        if mate is None or not 0 < sign * mate <= moves:
            return set()
        return {m for m, line in lines.items() if not (line.score.mate is not None and sign * line.score.mate > 0)}


def _line(line: Line) -> dict:
    return line.to_json()


def _unline(d: dict) -> Line:
    return Line.from_json(d)


def scan_from_json(d: dict) -> tuple[Line, dict[str, Line]]:
    return _unline(d["best"]), {m: _unline(l) for m, l in d["lines"].items()}


def annotated(row: tuple[int, dict] | None, u: Unit | set[str]) -> bool:
    """A saved annotation (depth, data) answers `u` (a position, or the moves played there): made under the current
    stopping rule, and it has a line for every move played there (new games may have played others since)."""
    moves = set(u.played) if isinstance(u, Unit) else u
    return row is not None and row[1].get("criterion") == stopping.VERSION and moves <= set(row[1]["lines"])


def annotate_game(
    an,
    cfg: Config,
    game: Game,
    codes: tuple[int, int | None],
    have: dict,
    put: Callable[[str, int, int, int, dict], None],
    tick: Callable[[], None] = lambda: None,
) -> int:
    """Annotate the moves of `game` the cache has no annotation for yet: last position first. `codes`: the side
    codes of the moves of the player the game is followed for, and of their opponent (None: not annotated).
    `have`: the annotations so far (updated as rows are written); `put(key, ply, code, depth, data)` writes one.
    `tick` before each position annotated. Returns how many positions were annotated."""
    boards = [chess.Board()]
    for u in game.moves:
        b = boards[-1].copy(stack=False)
        b.push_uci(u)
        boards.append(b)
    user = chess.WHITE if game.user_is_white else chess.BLACK
    cfg_thresholds = stopping.thresholds(cfg)
    value: dict[int, Line] = {}  # ply → the value of the position reached there (its best line), White's view

    def value_at(ply: int) -> Line:
        """The value of the position at `ply`: the game's end, its search, or (a single legal move) the next's."""
        if ply not in value:
            b = boards[ply]
            if b.is_game_over():
                value[ply] = Line(terminal(b), [], 0)
            elif b.legal_moves.count() == 1 and ply < len(game.moves):
                value[ply] = value_at(ply + 1)
            else:
                value[ply] = an.annotate(b)["lines"][0]
        return value[ply]

    done = 0
    for ply in reversed(range(len(game.moves))):
        board, u = boards[ply], game.moves[ply]
        code = codes[0] if board.turn == user else codes[1]
        if code is None or board.legal_moves.count() < 2:
            continue
        key = fen_key(board.fen())
        row = have.get((key, ply, code))
        if annotated(row, {u}):
            continue
        tick()
        white = board.turn == chess.WHITE
        ev = an.annotate(board, [u])
        by = {l.moves[0]: l for l in ev["lines"] if l.moves}
        line = by.get(u)
        if line is None:
            after = value_at(ply + 1)
            loss = max(0.0, ev["lines"][0].score.win_pct(white) - after.score.win_pct(white))
            nxt = boards[ply + 1]
            if (
                stopping.near_threshold(loss, cfg_thresholds)
                and ev["why"] == "stable"  # neither searched deeper already (by another game), capped, nor a mate
                and not nxt.is_game_over()
                and nxt.legal_moves.count() > 1
                and an.annotate(nxt)["why"] == "stable"
            ):  # the grade hangs on two searches: take both a little further
                ev = an.annotate(board, [u], deeper=stopping.EXTEND)
                value[ply + 1] = after = an.annotate(nxt, deeper=stopping.EXTEND)["lines"][0]
                by = {l.moves[0]: l for l in ev["lines"] if l.moves}
            line = by.get(u) or Line(after.score, [u, *after.moves], after.depth)
        old = row[1] if row is not None and row[1].get("criterion") == stopping.VERSION else {"lines": {}}
        best = ev["lines"][0]
        data = {
            "criterion": stopping.VERSION,
            "best": _line(best),
            "lines": {**old["lines"], u: _line(line)},
        }
        depth = min((l.depth or 0) for l in ev["lines"])
        put(key, ply, code, depth, data)
        have[(key, ply, code)] = (depth, data)
        done += 1
    return done


def positions(by_ply: dict[int, dict[str, stats.Pos]], ply: int, mine: bool) -> list[Unit]:
    """The positions at `ply` where that side (yours, or your opponents') played, with a choice to make."""
    out = []
    for pos in by_ply.get(ply, {}).values():
        played = {u: st for u, st in pos.moves.items() if (st.mine if mine else st.opp)}
        if not played:
            continue
        board = chess.Board(pos.fen)
        if board.legal_moves.count() < 2:
            continue
        out.append(Unit(pos, mine, board, played))
    return out


class Annotator:
    def __init__(self, analyser, cfg: Config, tracker: Tracker):
        self.an, self.cfg, self.tracker = analyser, cfg, tracker
        self.analysed = 0  # positions scanned in this run
        self._graded: dict[str, dict[int, int]] = {}

    def scan(self, units: list[Unit], ply: int, tick: Callable[[], None]) -> None:
        """Scan each position (the tracker's current stage counts them); `tick` between positions."""
        for i, u in enumerate(units):
            tick()
            self.tracker.position(f"ply {ply}: position {i + 1} of {len(units)}")
            u.scan = self.an.scan(u.board, list(u.played))
            self.analysed += 1
            self.tracker.advance()

    def scores_of(self, game: Game) -> list[Score | None]:
        """The engine's score of each position of the game (White's view), from the searches in the cache: a
        position searched itself, else the score of the move played from the position before it."""
        boards = [chess.Board()]
        for m in game.moves:
            b = boards[-1].copy(stack=False)
            b.push_uci(m)
            boards.append(b)
        evs = [self.an.cached(b) for b in boards]
        out: list[Score | None] = []
        for i, ev in enumerate(evs):
            score = ev.lines[0].score if ev and ev.lines else None
            if score is None and i and evs[i - 1]:
                before = evs[i - 1]
                score = next((l.score for l in before.lines if l.moves and l.moves[0] == game.moves[i - 1]), None)
            out.append(score)
        return out

    def nags(self, game: Game, skip: set[int]) -> dict[int, int]:
        """The NAGs of a game's other moves, graded once per run (the analyser caches the searches)."""
        if game.key not in self._graded:
            label = f"Grading the moves of {game.white} – {game.black}"
            with self.tracker.sub("cards", label, total=len(game.moves), unit="positions", step="grading the moves"):
                self._graded[game.key] = game_nags(  # puzzle plies are graded in full already
                    game, self.an, self.cfg, skip, lambda i, n: self.tracker.advance() if i else None
                )
        return self._graded[game.key]
