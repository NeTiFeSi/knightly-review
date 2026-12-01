"""The solution tree of a puzzle: which later positions of a mistake's lines become notes of their own (#81).

Terms: *we* (the solver) is the side the card is reviewed from, *the opponent* the other side. Win% is the engine's
expected score (WDL, wins + draws / 2) from the solver's view; a move's *loss* is how far its Win% is below the
best move's. A note has at most two cards, and a card is one full move: our choice and the opponent's reply to it
(`Tree.fill`). The tree is never written into a card beyond that: it only finds the notes (`Decision`).

From a puzzle's answers (the accepted moves of the mistake's position; for the punishment, its best move), the
lines are followed ply by ply:

- **The opponent's turn:** its replies within `FOLLOW_GOOD` (1 %) of its best are followed.
- **Our turn**, position X. A move is *accepted* when it loses less than `ACCEPT` (3 %), *refused* from 3 % to
  less than `FORBID` (10 %), *forbidden* from 10 % on.
  - **Only move** (the second-best move loses 10 % or more): X is a note, and the line goes on below the move.
  - **One accepted move, the second refused**: X is left out (no note) and the line ends.
  - **Two or more accepted moves whose lines converge** (`_converge`: the target is the nearest position they
    share): X is a note, and the tree runs towards the target only (`_reach`, which remembers the positions that
    failed and with how many plies left); the notes of the run are made once it proves the target is reached.
  - **Otherwise** (no convergence): the line ends, no note.
- **Cuts**, at both sides' turns: a *drawish* position (its best line draws more than half of the games: d > w + l)
  except the positions of the mistake itself (the puzzle's two positions); a position whose best Win% is more than
  `cfg.build.deviation_limit` (3 %) away from the reference, either way. The reference is the best Win% of the
  puzzle's position (`deviation_mode` "root"), or the best of the position's ancestors ("best_so_far"); in the
  punishment's tree, from the punisher's view. A cut at the opponent's first (best) reply ends its sibling replies
  too; at a later reply, only that reply ends.
- **Stops:** game over; a draw by rule (repetition, fifty moves, lack of material, stalemate); a decided game
  (`select.decided`); a forced mate seen by Stockfish; `cfg.annotate.tree_max_plies` (or `SAFETY_PLIES`) plies from
  the puzzle; inside a run, a position already confirmed to reach the target.

Mate puzzles keep the earlier rules (`Tree._mate`): the shortest mate for the solver, the longest resistance for
the defender, and the solver's line goes on only while no other, slower mate is available.

Each position gets the full search (`select.grade_position`, every legal move) only where every move is needed (the
PVs of a convergence, a `decided` verdict); everywhere else a probe (`analyser.probe`: the good moves and the first
other one) answers.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field

import chess

from .cache import fen_key
from .config import Config
from .model import CardSpec, Choice, Line
from .progress import Tracker
from .select import ACCEPTED, Graded, _graded, decided, decided_text, grade_position

FOLLOW_GOOD = 1.0  # the opponent's replies this close to its best (win-rate points) are followed; fixed on purpose
ACCEPT = 3.0  # below the puzzle's position, a move losing less than this is accepted
FORBID = 10.0  # a move losing this much or more is forbidden (in between: refused)
GAP = 5.0  # mate puzzles: the solver's line goes on when the best move outside the good ones loses at least this much
SAFETY_PLIES = 80  # a line never goes on longer than this (`cfg.annotate.tree_max_plies` unset)
DYNAMIC = True  # probe first, full search only where needed (`_look`); False: a full search everywhere
STOP, CUT = "stop", "cut"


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
    """A position of the solver that is a note of its own (see stages/build.py)."""

    before_fen: str  # the position before the opponent's last move
    reply: Choice  # that move
    fen: str  # the decision position (full FEN)
    ply: int  # half-moves played there
    good: list[str]  # the accepted moves, UCI
    depth: int  # plies from the puzzle's first position
    solver: chess.Color


@dataclass
class _Look:
    graded: list[Graded]  # best first
    by_move: dict[str, Line]

    @property
    def best(self) -> Line:
        return self.by_move[self.graded[0].move]


@dataclass(frozen=True)
class _Ctx:
    solver: chess.Color
    start: int  # length of the move stack at the puzzle's position
    reference: float  # the best Win% of the puzzle's position, from the solver's view
    path: tuple[float, ...]  # the best Win% of each ancestor of the position, the puzzle's first

    def child(self, win: float) -> _Ctx:
        return dataclasses.replace(self, path=(*self.path, win))


@dataclass
class _Region:
    """The accepted lines of a position that converge, and the target of each (`_converge`)."""

    lines: list[str]  # the first move of each line taking part, best first
    target: dict[str, str]  # first move -> the fen key of its target
    limit: dict[str, int]  # target -> the ply (from the position) by which a branch must reach it


@dataclass
class _Run:
    confirmed: set[str] = field(default_factory=set)  # positions proven to lead to the target
    # (fen key, target) -> the most plies left with which the position was searched and did not reach the target:
    # with as many left or fewer, it fails again.
    failed: dict[tuple[str, str], int] = field(default_factory=dict)
    found: list[Decision] = field(default_factory=list)  # the notes of our positions that were not pruned
    only: dict[str, list[str]] = field(default_factory=dict)  # as `Tree.only`


def _kind(graded: list[Graded]) -> str:
    """What our position is, from its moves best first: 'only' (an only move: the second best loses `FORBID` or
    more), 'many' (two accepted moves or more) or 'one' (one accepted move, the second refused)."""
    second = graded[1].loss if len(graded) > 1 else math.inf
    if second >= FORBID:
        return "only"
    return "many" if sum(g.loss < ACCEPT for g in graded) >= 2 else "one"


def _good_set(graded: list[Graded]) -> tuple[list[Graded], str]:
    """The followed moves of a position and what kind of position it is: 'mating' (the side to move mates),
    'mated' (it is being mated) or 'plain' (the moves within `FOLLOW_GOOD` of the best)."""
    mating = [g for g in graded if g.mate is not None and g.mate > 0]
    if mating:
        shortest = min(g.mate for g in mating)  # type: ignore[type-var]
        return [g for g in mating if g.mate == shortest], "mating"
    if graded and all(g.mate is not None and g.mate < 0 for g in graded):
        longest = min(g.mate for g in graded)  # type: ignore[type-var]
        return [g for g in graded if g.mate == longest], "mated"
    return [g for g in graded if g.loss <= FOLLOW_GOOD], "plain"


def _drawish(line: Line) -> bool:
    """Whether `line` (a position's best) draws more often than it is decided (WDL: d > w + l)."""
    w, d, l = line.score.wdl or (0, 0, 0)
    return line.score.mate is None and d > w + l


def _wins_most(board: chess.Board, line: Line) -> bool:
    """Whether the side to move wins more than half of the games after `line` (WDL)."""
    w, d, l = line.score.wdl or (0, 1, 0)
    return 2 * (w if board.turn == chess.WHITE else l) > w + d + l


def _positions(board: chess.Board, moves: list[str]) -> list[str]:
    """The fen key of each position along `moves` from `board`, in ply order (ply 1 first)."""
    b = board.copy(stack=False)
    out = []
    for m in moves:
        mv = chess.Move.from_uci(m)
        if mv not in b.legal_moves:
            break
        b.push(mv)
        out.append(fen_key(b.fen()))
    return out


def _converge(board: chess.Board, look: _Look, tolerance: int) -> _Region | None:
    """Where the accepted lines of `board` (our turn; `look` a full search, each line with its PV) meet.

    Every position in the PV of a forbidden move is never a target. Line 1 takes part; each later accepted line
    takes part when it shares a position that is not forbidden with every earlier line taking part, and its target
    is the first one it shares (the nearest on its PV). Line 1's target is the first position it shares with line 2;
    when line 2 shares none, nothing converges (None). Refused lines take no part. A target's limit is the deepest
    ply where it appears in the PVs of the lines taking part, plus `tolerance`."""
    pvs = {g.move: _positions(board, look.by_move[g.move].moves) for g in look.graded}
    forbidden = {k for g in look.graded if g.loss >= FORBID for k in pvs[g.move]}
    accepted = [g.move for g in look.graded if g.loss < ACCEPT]
    taking: list[str] = []
    shared: set[str] = set()
    target: dict[str, str] = {}
    for i, move in enumerate(accepted):
        keys = [k for k in pvs[move] if k not in forbidden]
        if i == 0:
            taking.append(move)
            shared = set(keys)
            continue
        common = [k for k in keys if k in shared]
        if not common:
            if i == 1:
                return None
            continue
        target[move] = common[0]
        if i == 1:
            first = accepted[0]
            target[first] = next(k for k in pvs[first] if k in set(common))
        taking.append(move)
        shared &= set(keys)
    limit = {}
    for t in set(target.values()):
        plies = [pvs[m].index(t) + 1 for m in taking if t in pvs[m]]
        limit[t] = max(plies) + tolerance
    return _Region(lines=taking, target=target, limit=limit)


class Tree:
    """The solution trees of one mistake (its two puzzles share it): the notes found (`decisions`) and what the
    cards need to show the replies (`fill`)."""

    def __init__(self, an, cfg: Config, tracker: Tracker | None = None, protected: set[str] | frozenset = frozenset()):
        """`protected`: the fen keys of the mistake's positions (never cut as drawish, never a note of the tree)."""
        self.an = an
        self.user_cfg = cfg
        self.cfg = dataclasses.replace(cfg, annotate=dataclasses.replace(cfg.annotate, good_move=FOLLOW_GOOD))
        self.tracker = tracker
        self.protected = set(protected)
        self.visited: set[str] = set(protected)  # our positions already classified
        self.decisions: list[Decision] = []
        self.reasons: dict[str, str] = {}  # fen key -> why a line ends there (shown with the move that leads there)
        self.only: dict[str, list[str]] = {}  # fen key of a position right before a target -> the replies reaching it
        self.nodes = 0
        self.max_plies = cfg.annotate.tree_max_plies or SAFETY_PLIES
        self._looks: dict[tuple[str, bool], _Look | None] = {}

    # --- searches
    def _look(self, board: chess.Board, solver_to_move: bool) -> _Look | None:
        """The graded moves of `board`, best first, from the cheapest search that answers the rules: a probe of the
        good moves (the solver's: within `ACCEPT`, telling `FORBID` apart; the opponent's: within `FOLLOW_GOOD`) and
        the first other one, or the full search when it is cached or the side to move may win whatever it plays
        (`decided` True needs every move). None: no move."""
        key = (fen_key(board.fen()), solver_to_move)
        if key in self._looks:
            return self._looks[key]
        tr = self.tracker
        self.nodes += 1
        if tr:
            tr.plan(1)
            tr.message(f"Solution tree: {self.nodes} positions so far", step=f"ply {board.ply()}", force=False)
        look = None
        if not DYNAMIC:
            look = self._full(board)
        else:
            ev = self.an.probe(board, ACCEPT if solver_to_move else FOLLOW_GOOD, FORBID if solver_to_move else None)
            if ev.lines and ev.lines[0].moves:
                best = ev.lines[0]
                if ev.source != "probe" or (best.score.mate is None and _wins_most(board, best)):
                    look = self._full(board)
                else:
                    by_move = {l.moves[0]: l for l in ev.lines if l.moves}
                    look = _Look(sorted(_graded(board, by_move, self.cfg, self.an), key=lambda g: g.loss), by_move)
        if tr:
            tr.advance()
        self._looks[key] = look
        return look

    def _full(self, board: chess.Board) -> _Look | None:
        graded, by_move = grade_position(board, self.an, self.cfg)
        return _Look(sorted(graded, key=lambda g: g.loss), by_move) if graded else None

    def _choice(self, board: chess.Board, look: _Look | None, move: str) -> Choice:
        """`move` of `board` as a card shows it (its NAG and score), from `look` or else the full search."""
        if look is None or move not in look.by_move:
            look = self._full(board)
        assert look is not None and move in look.by_move
        g = next(g for g in look.graded if g.move == move)
        return Choice(move=move, nag=g.nag, score=look.by_move[move].score)

    # --- the rules
    def _win(self, look: _Look, ctx: _Ctx) -> float:
        return look.best.score.win_pct(ctx.solver == chess.WHITE)

    def _status(self, board: chess.Board, ctx: _Ctx) -> tuple[str, _Look | None]:
        """(STOP, CUT or '', the position's look). A stop ends the line; a cut too, and at the opponent's first
        reply it also ends the sibling replies."""
        key = fen_key(board.fen())
        if board.is_checkmate():
            return STOP, None
        reason = draw_reason(board)
        if reason:
            self.reasons[key] = reason
            return STOP, None
        if board.is_game_over() or len(board.move_stack) - ctx.start >= self.max_plies:
            return STOP, None
        look = self._look(board, board.turn == ctx.solver)
        if look is None:
            return STOP, None
        best = look.best
        if best.score.mate is not None:  # a forced mate ends the line of a puzzle that is not a mate
            self.reasons[key] = f"Mate in {abs(best.score.mate)} according to Stockfish."
            return STOP, look
        verdict = decided(board, look.by_move)
        if verdict is not None:
            self.reasons[key] = decided_text(board, verdict)
            return STOP, look
        if key not in self.protected and _drawish(best):
            self.reasons[key] = "A draw with best play."
            return CUT, look
        b = self.user_cfg.build
        ref = max(ctx.path) if b.deviation_mode == "best_so_far" else ctx.reference
        if abs(self._win(look, ctx) - ref) > b.deviation_limit + 1e-9:
            return CUT, look
        return "", look

    def _decide(self, board: chess.Board, ctx: _Ctx, good: list[str], lead: tuple[str, Choice]) -> None:
        self.decisions.append(
            Decision(
                before_fen=lead[0],
                reply=lead[1],
                fen=board.fen(),
                ply=board.ply(),
                good=list(good),
                depth=len(board.move_stack) - ctx.start,
                solver=ctx.solver,
            )
        )

    def _after_ours(self, board: chess.Board, ctx: _Ctx) -> None:
        """`board` is the position after our move (the opponent to move): follow the opponent's good replies."""
        status, look = self._status(board, ctx)
        if status or look is None:
            return  # our move is a leaf (its card still shows the replies)
        inner = ctx.child(self._win(look, ctx))
        here = board.fen()
        for i, g in enumerate(_good_set(look.graded)[0]):
            board.push_uci(g.move)
            try:
                st, ours = self._status(board, inner)
                if st == CUT and i == 0:
                    return  # the best reply is cut: the others are leaves too
                if st or ours is None:
                    continue
                lead = (here, Choice(move=g.move, nag=g.nag, score=look.by_move[g.move].score))
                self._ours(board, inner, ours, lead)
            finally:
                board.pop()

    def _ours(self, board: chess.Board, ctx: _Ctx, look: _Look, lead: tuple[str, Choice], deep: bool = True) -> None:
        """Our turn at `board`, a position reached by the tree (`look`: its search): a note, or a leaf. `deep` False:
        only the note of this position (and of the run towards its target), nothing below an only move."""
        key = fen_key(board.fen())
        if key in self.visited:
            return
        self.visited.add(key)
        inner = ctx.child(self._win(look, ctx))
        if board.legal_moves.count() == 1:  # nothing to choose: no note, the line goes on
            if deep:
                board.push_uci(look.graded[0].move)
                try:
                    self._after_ours(board, inner)
                finally:
                    board.pop()
            return
        kind = _kind(look.graded)
        if kind == "many":
            fresh = self._full(board)  # every move's PV, for the convergence
            if fresh is None:
                return
            look = fresh
            kind = _kind(look.graded)
        if kind == "only":
            self._decide(board, ctx, [look.graded[0].move], lead)
            if deep:
                board.push_uci(look.graded[0].move)
                try:
                    self._after_ours(board, inner)
                finally:
                    board.pop()
            return
        if kind != "many":
            return  # one accepted move that is not an only move: left out
        region = _converge(board, look, self.user_cfg.build.target_tolerance)
        if region is not None:
            self._run(board, ctx, inner, region, lead)

    def _run(self, board: chess.Board, ctx: _Ctx, inner: _Ctx, region: _Region, lead: tuple[str, Choice]) -> None:
        """The run towards the targets of `region` from `board` (our turn): a depth-first search where we play the
        accepted moves and the opponent its good replies, or only the move that reaches the target when it has one.
        A branch that has not reached its target by the target's limit is pruned. The notes (this position's,
        accepting the moves that reach their target, and every position of ours that was not pruned) are made only
        once a target is reached."""
        run = _Run()
        kept = []
        for move in region.lines:
            t = region.target[move]
            board.push_uci(move)
            try:
                if self._reach(board, inner, t, 1, region.limit[t], run, None):
                    kept.append(move)
            finally:
                board.pop()
        if not kept:
            return  # nothing reaches a target: a leaf, no note
        self._decide(board, ctx, kept, lead)
        for d in run.found:
            key = fen_key(d.fen)
            if key not in self.visited:
                self.visited.add(key)
                self.decisions.append(d)
        self.only.update(run.only)

    def _reach(
        self,
        board: chess.Board,
        ctx: _Ctx,
        target: str,
        ply: int,
        limit: int,
        run: _Run,
        lead: tuple[str, Choice] | None,
    ) -> bool:
        """Whether `board` (`ply` plies from the run's position) leads to `target` within `limit`. The ply limit of
        the tree bounds the depth of the search, the run's stack: a branch past it is pruned."""
        key = fen_key(board.fen())
        if key == target or key in run.confirmed:
            return True
        left = limit - ply
        if left <= 0 or run.failed.get((key, target), -1) >= left:
            return False
        status, look = self._status(board, ctx)
        if status or look is None:
            run.failed[(key, target)] = left
            return False
        inner = ctx.child(self._win(look, ctx))
        here = board.fen()
        ours = board.turn == ctx.solver
        direct: list[str] = []
        if ours:
            moves = [g.move for g in look.graded if g.loss < ACCEPT]
        else:
            for m in board.legal_moves:
                board.push(m)
                if fen_key(board.fen()) == target:
                    direct.append(m.uci())
                board.pop()
            moves = direct or [g.move for g in _good_set(look.graded)[0]]
        ok = []
        for m in moves:
            nxt = None if ours else (here, self._choice(board, look, m))
            board.push_uci(m)
            try:
                if self._reach(board, inner, target, ply + 1, limit, run, nxt):
                    ok.append(m)
            finally:
                board.pop()
        if not ok:
            run.failed[(key, target)] = max(left, run.failed.get((key, target), -1))
            return False
        run.confirmed.add(key)
        if direct:
            run.only[key] = ok
        if ours and lead is not None:
            run.found.append(
                Decision(
                    before_fen=lead[0],
                    reply=lead[1],
                    fen=board.fen(),
                    ply=board.ply(),
                    good=ok,
                    depth=len(board.move_stack) - ctx.start,
                    solver=ctx.solver,
                )
            )
        return True

    # --- mate puzzles: the earlier rules
    def _mate(self, board: chess.Board, ch: Choice, ctx: _Ctx, before_fen: str, seen: set[str]) -> None:
        """`board` is the position after `ch.move`: in a mate puzzle, follow the shortest mates of the solver and the
        longest resistance of the defender; the solver's line goes on only while no other, slower mate is there."""
        if board.is_checkmate():
            return
        key = fen_key(board.fen())
        reason = draw_reason(board)
        if reason:
            self.reasons[key] = reason
            return
        if key in seen or len(board.move_stack) - ctx.start >= self.max_plies:
            return
        look = self._full(board)
        if look is None:
            return
        good, kind = _good_set(look.graded)
        solver_to_move = board.turn == ctx.solver
        if solver_to_move:
            rest = [g for g in look.graded if g not in good]
            if kind == "mated":
                return  # the solver is being mated
            if kind == "mating":
                if any(g.mate is not None and g.mate > 0 for g in rest):
                    return  # other mates are available too: many ways to win
            elif not rest or min(g.loss for g in rest) < GAP:
                return
        seen.add(key)
        if solver_to_move and before_fen:
            self._decide(board, ctx, [g.move for g in good], (before_fen, Choice(ch.move, ch.nag, ch.score)))
        here = board.fen()
        for g in good:
            board.push_uci(g.move)
            try:
                self._mate(board, Choice(g.move, g.nag, look.by_move[g.move].score), ctx, here, seen)
            finally:
                board.pop()

    # --- entry points
    def grow(self, board: chess.Board, card: CardSpec, solver: chess.Color, include_played: bool = False) -> None:
        """Grow the tree under the answers of `card`, a puzzle at `board` (which carries the moves that led to it, for
        the draw rules). `solver`: the colour finding the answer. `include_played`: the card's main move is its
        answer (the punishment puzzle: the tree grows below it alone)."""
        start = len(board.move_stack)
        if card.mate:
            ctx = _Ctx(solver=solver, start=start, reference=0.0, path=())
            answers = ([card.played] if include_played else []) + [a for a in card.alternatives if a.nag in ACCEPTED]
            seen = set(self.protected)
            for ch in answers:
                board.push_uci(ch.move)
                try:
                    self._mate(board, ch, ctx, "", seen)
                finally:
                    board.pop()
            return
        best = card.played if include_played else card.alternatives[0]
        ref = best.score.win_pct(solver == chess.WHITE)
        ctx = _Ctx(solver=solver, start=start, reference=ref, path=(ref,))
        answers = [card.played] if include_played else [a for a in card.alternatives if a.nag in ACCEPTED]
        for ch in answers:
            board.push_uci(ch.move)
            try:
                self._after_ours(board, ctx)
            finally:
                board.pop()

    def decide_at(self, board: chess.Board, reply: Choice) -> list[Decision]:
        """The note of the position after `reply` (the opponent's move from `board`), as a tree that reached it would
        make it, its own best Win% as the reference (repairing a note of a tree, whose root is not known). Empty
        when it is no note under these rules."""
        here = board.fen()
        after = board.copy()
        after.push_uci(reply.move)
        key = fen_key(after.fen())
        self.protected.add(key)
        look = self._full(after)
        if look is None or after.legal_moves.count() < 2:
            return []
        start = len(after.move_stack)
        lead = (here, reply)
        if any(g.mate is not None and g.mate > 0 for g in look.graded):  # a mate: the earlier rules
            good, _ = _good_set(look.graded)
            rest = [g for g in look.graded if g not in good]
            if any(g.mate is not None and g.mate > 0 for g in rest):
                return []
            ctx = _Ctx(solver=after.turn, start=start, reference=0.0, path=())
            self._decide(after, ctx, [g.move for g in good], lead)
            return self.decisions
        ref = look.best.score.win_pct(after.turn == chess.WHITE)
        ctx = _Ctx(solver=after.turn, start=start, reference=ref, path=(ref,))
        status, _ = self._status(after, ctx)
        if status:
            return []
        self.visited.discard(key)
        self._ours(after, ctx, look, lead, deep=False)
        return self.decisions

    # --- the cards
    def replies(self, board: chess.Board, move: str) -> list[Choice]:
        """The opponent's replies to `move` of `board` as a card shows them: every one within `FOLLOW_GOOD` of its
        best (a mate: the shortest, or the longest resistance), or only the one that reaches a target."""
        board.push_uci(move)
        try:
            if board.is_game_over() or draw_reason(board):
                return []
            key = fen_key(board.fen())
            look = self._look(board, False)
            if look is None:
                return []
            moves = self.only.get(key) or [g.move for g in _good_set(look.graded)[0]]
            out = []
            for m in moves:
                c = self._choice(board, look, m)
                board.push_uci(m)
                c.comment = self.reasons.get(fen_key(board.fen()), "")
                board.pop()
                out.append(c)
            return out
        finally:
            board.pop()

    def fill(self, board: chess.Board, choices: list[Choice]) -> list[Choice]:
        """Each of `choices` (moves of `board`) as a card shows it: the opponent's replies below it, and why the line
        ends after it when the tree knows."""
        for c in choices:
            c.children = self.replies(board, c.move)
            board.push_uci(c.move)
            c.comment = self.reasons.get(fen_key(board.fen()), "")
            board.pop()
        return choices
