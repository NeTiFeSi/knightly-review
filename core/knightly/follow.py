"""The solution tree of a puzzle: the good moves of both sides, followed until a stop.

From a puzzle's answers (`CardSpec.alternatives` accepted as good, and for the punishment puzzle also
its main move), each line is followed position by position. A position gets the full search
(`select.grade_position`, every legal move) only where the tree needs every move graded: where the solver's
line goes on (it becomes a card), or where the side to move may win whatever it plays. Everywhere else a
probe (`analyser.probe`: the good moves and the first other one) answers the rules below (`_look`):

- **Good moves** are the ones within `FOLLOW_GOOD` (1 %, fixed, not the user's `good_move`) of the best.
  A mate puzzle keeps the shortest mate for the solver and the longest resistance for the defender.
- **The defender** (the side not solving) always branches on all its good replies.
- **The solver's positions** are followed only when the gap between the good moves and the best other
  move is at least `GAP` (5 %); a smaller gap ends the line. In a mate puzzle the line ends when another,
  slower mate is also available, or when the solver is being mated.
- A line also ends at: game over; a draw by repetition, the fifty-move rule or lack of material; a
  decided game (no move can change the result, see `select.decided`); a drawish position (its best line
  draws `DRAWISH`, 90 %, of the games or more: the moves that keep the draw are many and alike, and the
  defender's good replies are what made trees explode); in a puzzle that is not a mate, a
  position where Stockfish sees a forced mate; a position already written in this note (it is a leaf
  that says it transposes; the card jumps to the position's continuation); `SAFETY_PLIES` plies.
- At the solver's positions every legal move is written (the good ones followed, the others as one-ply
  graded variations) so a wrong move gets graded.

The line ends on the move that led to the stop: the position of the stop is not written.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass, field

import chess

from .cache import fen_key
from .config import Config
from .engine.stopping import win_pct
from .model import CardSpec, Choice, Line
from .progress import Tracker
from .select import ACCEPTED, Graded, _choices, _graded, decided, decided_text, grade_position

FOLLOW_GOOD = 1.0  # a move this close to the best (win-rate points) is followed; fixed on purpose
GAP = 5.0  # the solver's line goes on when the best move outside the good ones loses at least this much
SAFETY_PLIES = 80  # a line never goes on longer than this (it would take a pathological position)
DRAWISH = 0.9  # a position whose best line draws this share of the games (WDL) or more ends the line
DYNAMIC = True  # probe first, full search only where needed (`_look`); False: a full search everywhere
TREE_MAX_POSITIONS = 300  # a note's trees stop growing after this many positions (#116; the notes so far are kept)
CUT_TEXT = "Not analysed further: the run's time or size limit."
DECIDED_PCT = 97.0  # a position where the solver's best line wins this share of the games, or loses all but (100 - this), ends the line (#116)


def draw_reason(board: chess.Board) -> str:
    """Why the game is drawn on `board` (with its move history), or ''."""
    if board.is_stalemate():
        return "Stalemate."
    if board.is_repetition(3):
        return "Draw by threefold repetition."
    if board.is_fifty_moves():
        return "Draw by the fifty-move rule."
    if board.is_insufficient_material():
        return "Draw: not enough material."
    return ""


@dataclass
class Decision:
    """A position of the solver where the tree continues: a card of its own (see stages/build.py)."""

    before_fen: str  # the position before the opponent's last move
    reply: Choice  # that move, as written in the tree
    fen: str  # the decision position (full FEN)
    ply: int  # half-moves played there
    choices: list[Choice]  # the graded moves of the position, best first (the good ones carry the tree below them)
    good: list[str]  # the followed (good) moves, UCI
    depth: int  # plies from the puzzle's first position
    solver: chess.Color


@dataclass
class TreeState:
    """What the trees of one note share: the positions searched, and whether a tree was cut short (#116)."""

    max_nodes: int = TREE_MAX_POSITIONS
    nodes: int = 0
    cut: bool = False


@dataclass
class _Ctx:
    an: object
    cfg: Config  # with good_move = FOLLOW_GOOD
    solver: chess.Color
    mate: bool  # a mate puzzle: Stockfish alone, followed to the end
    seen: set[str]  # positions written in this note
    start: int  # length of the move stack at the puzzle position
    tracker: Tracker | None = None
    max_plies: int = 0  # >0: stop after this many plies from the answer (the answer and one reply)
    decisions: list[Decision] = field(default_factory=list)
    stop: Callable[[], bool] | None = None  # True: the run's time is up or it was cancelled (checked per position)
    state: TreeState = field(default_factory=TreeState)


def _join(a: str, b: str) -> str:
    return f"{a} {b}".strip()


def _good_set(graded: list[Graded]) -> tuple[list[Graded], str]:
    """The followed moves of a position and what kind of position it is: 'mating' (the side to move mates),
    'mated' (it is being mated) or 'plain'."""
    mating = [g for g in graded if g.mate is not None and g.mate > 0]
    if mating:
        shortest = min(g.mate for g in mating)  # type: ignore[type-var]
        return [g for g in mating if g.mate == shortest], "mating"
    if graded and all(g.mate is not None and g.mate < 0 for g in graded):
        longest = min(g.mate for g in graded)  # type: ignore[type-var]
        return [g for g in graded if g.mate == longest], "mated"
    return [g for g in graded if g.loss <= FOLLOW_GOOD], "plain"


def _drawish(line: Line) -> bool:
    """Whether `line` (a position's best) draws at least `DRAWISH` of the games (WDL): the line ends there."""
    w, d, l = line.score.wdl or (0, 0, 0)
    return line.score.mate is None and w + d + l > 0 and d >= DRAWISH * (w + d + l)


def _wins_most(board: chess.Board, line: Line) -> bool:
    """Whether the side to move wins more than half of the games after `line` (WDL)."""
    w, d, l = line.score.wdl or (0, 1, 0)
    return 2 * (w if board.turn == chess.WHITE else l) > w + d + l


def _look(board: chess.Board, ctx: _Ctx, solver_to_move: bool) -> tuple[list[Graded], dict[str, Line]] | None:
    """The graded moves of `board` and their lines, from the cheapest search that answers what `_expand` asks.

    With `DYNAMIC` (and not in a mate puzzle), a probe first (`analyser.probe`: the good moves and the first other
    one). It is enough for a forced mate, for a lost game (`decided` False: the best move loses), for the
    defender's good replies, and for the solver's line ending (a close move under `GAP`, or every move good).
    The full search of every legal move runs only where the solver's line goes on (a decision: a card grades
    all its moves) or where the side to move may win whatever it plays (`decided` True needs every move).
    None: the solver's line ends, from the probe alone."""
    if not DYNAMIC or ctx.mate:
        return grade_position(board, ctx.an, ctx.cfg)
    ev = ctx.an.probe(board, FOLLOW_GOOD, GAP if solver_to_move else None)
    if not ev.lines or not ev.lines[0].moves:
        return [], {}  # a finished game: no move to grade
    if ev.source != "probe":
        return grade_position(board, ctx.an, ctx.cfg)  # a full search is cached already
    best = ev.lines[0]
    if best.score.mate is None and _wins_most(board, best):
        return grade_position(board, ctx.an, ctx.cfg)
    by_move = {l.moves[0]: l for l in ev.lines if l.moves}
    graded = _graded(board, by_move, ctx.cfg, ctx.an)
    if not solver_to_move or best.score.mate is not None or decided(board, by_move) is not None or _drawish(best):
        return graded, by_move
    good, _ = _good_set(graded)
    rest = [g for g in graded if g not in good]
    if not rest or min(g.loss for g in rest) < GAP:
        return None
    return grade_position(board, ctx.an, ctx.cfg)


def _expand(board: chess.Board, ch: Choice, ctx: _Ctx, before_fen: str = "") -> None:
    """`board` is the position after `ch.move` (played from `before_fen`): write what follows, or why the line
    ends."""
    if board.is_checkmate():
        return
    reason = draw_reason(board)
    if reason:
        ch.comment = _join(ch.comment, reason)
        return
    key = fen_key(board.fen())
    if key in ctx.seen:
        ch.comment = _join(ch.comment, "Transposes to a line above.")
        return
    limit = ctx.cfg.annotate.tree_max_plies or SAFETY_PLIES
    if len(board.move_stack) - ctx.start >= limit:
        return
    st = ctx.state
    if st.cut or st.nodes >= st.max_nodes or (ctx.stop is not None and ctx.stop()):
        st.cut = True  # not searched: the decisions found so far stay, and the line says it was cut
        ch.comment = _join(ch.comment, CUT_TEXT)
        return
    st.nodes += 1
    tr = ctx.tracker
    if tr:
        tr.plan(1)
        tr.message(f"Solution tree: {st.nodes} positions so far", step=f"ply {board.ply()}", force=False)
    solver_to_move = board.turn == ctx.solver
    looked = _look(board, ctx, solver_to_move)
    if tr:
        tr.advance()
    if looked is None:
        return  # the probe alone shows that the solver's line ends here
    graded, by_move = looked
    if not graded:
        return
    best_mate = next(iter(by_move.values())).score.mate if by_move else None
    if not ctx.mate and best_mate is not None:  # in a puzzle that is not a mate, a forced mate ends the line
        ch.comment = _join(ch.comment, f"Mate in {abs(best_mate)} according to Stockfish.")
        return
    if not ctx.mate:
        verdict = decided(board, by_move)
        if verdict is not None:
            ch.comment = _join(ch.comment, decided_text(board, verdict))
            return
        if _drawish(next(iter(by_move.values()))):
            ch.comment = _join(ch.comment, "A draw with best play.")
            return
        share = win_pct(next(iter(by_move.values())), ctx.solver == chess.WHITE)
        if share >= DECIDED_PCT or share <= 100 - DECIDED_PCT:
            # Both sides' positions: the defender's replies in a lost position are not worth a subtree each (#116).
            ch.comment = _join(ch.comment, f"Decided: the solver wins {share:.0f} % of the games.")
            return
    good, kind = _good_set(graded)
    if solver_to_move:
        rest = [g for g in graded if g not in good]
        if kind == "mated":
            return  # the solver is being mated
        if kind == "mating":
            if any(g.mate is not None and g.mate > 0 for g in rest):
                return  # other mates are available too: many ways to win
        elif not rest or min(g.loss for g in rest) < GAP:
            return
    ctx.seen.add(key)
    _, choices = _choices(graded, by_move, ctx.cfg, None)  # best first
    names = {g.move for g in good}
    for c in choices:
        if c.move in names:
            ch.children.append(c)
        elif solver_to_move:
            ch.children.append(c)  # a one-ply graded variation
    if solver_to_move and before_fen:
        ctx.decisions.append(
            Decision(
                before_fen=before_fen,
                reply=ch,
                fen=board.fen(),
                ply=board.ply(),
                choices=ch.children,
                good=[c.move for c in ch.children if c.move in names],
                depth=len(board.move_stack) - ctx.start,
                solver=ctx.solver,
            )
        )
    if ctx.max_plies and len(board.move_stack) - ctx.start >= ctx.max_plies - 1:
        return  # the answer and one reply are enough: the replies are not analysed
    for c in ch.children:
        if c.move in names:
            here = board.fen()
            board.push(chess.Move.from_uci(c.move))
            try:
                _expand(board, c, ctx, here)
            finally:
                board.pop()


def follow_puzzle(
    board: chess.Board,
    card: CardSpec,
    an,
    cfg: Config,
    *,
    solver: chess.Color,
    seen: set[str],
    include_played: bool = False,
    tracker: Tracker | None = None,
    max_plies: int = 0,
    stop: Callable[[], bool] | None = None,
    state: TreeState | None = None,
) -> list[Decision]:
    """Grow the solution tree under the answers of `card`, a puzzle at `board` (which carries the moves that
    led to it, for the repetition rules). `solver` is the colour finding the answer; `seen` the positions
    already written in the note (shared by its two puzzles). `include_played`: the card's main move is an
    answer too (the punishment puzzle). `max_plies=2`: only each answer and the opponent's reply (their
    positions are not analysed further). `stop` (true: out of time or cancelled) and `state` (shared by the
    note's trees, with its size cap): a tree stops before the next position, keeping the decisions found (#116). Returns the decision positions found
    (see `Decision`)."""
    ctx = _Ctx(
        an=an,
        cfg=dataclasses.replace(cfg, annotate=dataclasses.replace(cfg.annotate, good_move=FOLLOW_GOOD)),
        solver=solver,
        mate=card.mate,
        seen=seen,
        start=len(board.move_stack),
        tracker=tracker,
        max_plies=max_plies,
        stop=stop,
        state=state or TreeState(),
    )
    answers = ([card.played] if include_played else []) + [a for a in card.alternatives if a.nag in ACCEPTED]
    for ch in answers:
        here = board.fen()
        board.push(chess.Move.from_uci(ch.move))
        try:
            _expand(board, ch, ctx, here)
        finally:
            board.pop()
    return ctx.decisions


def trimmed(ch: Choice, levels: int = 1) -> Choice:
    """A copy of `ch` that keeps `levels` of the moves below it (1: the opponent's reply). The "transposes"
    comments go: the card does not follow lines any more."""
    comment = ch.comment.replace("Transposes to a line above.", "").strip()
    return Choice(
        move=ch.move,
        nag=ch.nag,
        score=ch.score,
        comment=comment,
        tag=ch.tag,
        why=ch.why,
        pv=ch.pv,
        children=[trimmed(c, levels - 1) for c in ch.children] if levels > 0 else [],
    )
