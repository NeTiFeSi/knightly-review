"""Grow an annotated game at one place, as the back of a card asks for it."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, ExitStack
from typing import Any

import chess
import chess.engine
import chess.pgn

from . import comments, moveinfo, nags, pgnfiles, ratings, reach, walk
from .engine.search import Searcher
from .options import Options
from .sources import pgn
from .tree import Annotator
from .winpct import Eval

LIVE_LINES = 2  # the live search starts with this many lines, and takes one more while its last line
LIVE_GAP = 5.0  # loses less expected score than this
LIVE_SETTLE = 10  # no line is added, and nothing reported, before this depth


def _wider(best: Eval, last: Eval, mover: chess.Color) -> bool:
    """Whether a live search whose lines go from `best` to `last` needs one more. From a forced mate, it takes lines
    until one is no mate, or a mate for the other side; otherwise until one loses `LIVE_GAP`."""
    if best.mate is not None:
        return last.mate is not None and last.winner == best.winner
    return nags.loss(best, last, mover) < LIVE_GAP


def live_lines(
    board: chess.Board, search: Callable[[int], AbstractContextManager[Any]]
) -> Iterator[tuple[int, dict[chess.Move, Eval]]]:
    """(depth, evaluations best first) as a search of `board` deepens. `search(n)` opens one with `n` lines, giving
    python-chess infos."""
    legal = board.legal_moves.count()
    n, reported = min(LIVE_LINES, legal), 0
    while True:
        lines: dict[int, Any] = {}
        widen, latest = False, None
        with search(n) as infos:
            for info in infos:
                if not info.get("pv") or "score" not in info or info.get("lowerbound") or info.get("upperbound"):
                    continue
                lines[info.get("multipv", 1)] = info
                depth = info.get("depth", 0)
                if len(lines) != n or any(i.get("depth") != depth for i in lines.values()):
                    continue
                evals = {lines[i]["pv"][0]: Eval.of(lines[i]["score"]) for i in range(1, n + 1)}
                latest = (depth, evals)
                if depth < LIVE_SETTLE:
                    continue
                best, last = next(iter(evals.values())), list(evals.values())[-1]
                if n < legal and _wider(best, last, board.turn):
                    widen = True
                    break
                if depth >= reported:
                    reported = depth
                    yield latest
        if not widen:
            if latest and not reported:  # it ended before `LIVE_SETTLE`
                yield latest
            return
        n += 1


HALFMOVES_SAFE = 80  # from here on, the 50-move rule may decide what a move is worth
DEEP = 30  # a position searched this deep needs no more, while others do
MATE_SETTLED = 16  # nor does one that is a forced mate at this depth
STEP = 4  # plies a position is deepened by before the next one gets its turn


class Depths:
    """How deep each position of a game has been searched, and which to search next: while the back of a card is open,
    Stockfish first finishes the position shown, then deepens the game's other positions, shallowest first, and only
    when none is left goes on with the shown one without a limit."""

    def __init__(self) -> None:
        self._known: dict[str, tuple[int, bool]] = {}

    def note(self, epd: str, depth: int, mate: bool) -> None:
        if depth >= self._known.get(epd, (-1, False))[0]:
            self._known[epd] = (depth, mate)

    def depth(self, epd: str) -> int:
        return self._known.get(epd, (0, False))[0]

    def settled(self, epd: str) -> bool:
        depth, mate = self._known.get(epd, (0, False))
        return depth >= DEEP or (mate and depth >= MATE_SETTLED)

    def open(self, epds: Iterable[str]) -> list[str]:
        """Those of `epds` that still want searching, shallowest first."""
        return sorted((e for e in dict.fromkeys(epds) if not self.settled(e)), key=self.depth)

    def target(self, epd: str) -> int:
        return min(DEEP, max(MATE_SETTLED, self.depth(epd) + STEP))


def positions(game: chess.pgn.Game, floor: int) -> list[tuple[chess.Board, int, bool]]:
    """Every position of `game` with a move to make, once: its board, the depth its moves' evaluations say it was
    searched to (`floor` for one that doesn't say, 0 without any), and whether it is a forced mate."""
    out: dict[str, tuple[chess.Board, int, bool]] = {}
    nodes: list[chess.pgn.GameNode] = [game]
    while nodes:
        node = nodes.pop()
        nodes.extend(reversed(node.variations))
        board = node.board()
        epd = board.epd()
        if epd in out or board.is_game_over():
            continue
        scored = [c for c in node.variations if c.eval() is not None]
        depth = min((c.eval_depth() or floor for c in scored), default=0)
        mate = bool(scored) and any(c.eval().is_mate() for c in scored if c.is_main_variation())
        out[epd] = (board, depth, mate)
    return list(out.values())


REPLY_MASS = 0.80
REPLIES = 6
REPLY_DEPTH = 14  # of the one search of every move that judges the opponent's likely replies


def likely(policy: Sequence[tuple[chess.Move, float]]) -> list[chess.Move]:
    """The moves of `policy` (most likely first) that a card shows for the opponent: up to 80 % of it, six at most."""
    out, total = [], 0.0
    for move, p in policy:
        if len(out) == REPLIES or total >= REPLY_MASS:
            break
        out.append(move)
        total += p
    return out


def replies(
    board: chess.Board, evals: dict[chess.Move, Eval], policy: Sequence[tuple[chess.Move, float]]
) -> list[dict]:
    """Maia-3's likely moves at `board`, judged by a search of every move, or of these and the best two (`evals`, best
    first). Stockfish's rank is only given by the former."""
    shown = {board.uci(m, chess960=True) for m in likely(policy)}
    judged = [j for j in judge(board, evals, policy) if j["uci"] in shown]
    if len(evals) < board.legal_moves.count():
        for j in judged:
            j["info"].pop("sf", None)
    return judged


THREAT_GAIN = 5.0  # what a threat wins beyond a free move, in expected score: as much as a ?! loses
THREAT_LINES = 5  # searched for threats: what the last of them wins is what any free move does,
FREE_MOVE = 6.0  # up to this much; more, and they are all threats,
LEVEL = 50.0  # but for what only brings a side back to this: any move does that by parrying a tactic of the other side
DECIDED = 700  # centipawns from which the expected score hardly moves: there a threat
DECIDED_GAIN = 0.25  # wins this share of them, as Stockfish versions score such positions very differently
THREAT_SECONDS = 2.0  # for each of the searches, which can take long in a decided position
GOOD = frozenset({nags.GOOD, nags.ONLY, nags.BRILLIANT})


def passed(board: chess.Board) -> chess.Board | None:
    """`board` as if the side to move had passed: what the other side then plays shows its threats. None in check."""
    if board.is_check() or board.is_game_over():
        return None
    other = board.copy(stack=False)
    other.turn, other.ep_square = not board.turn, None
    return other if any(other.legal_moves) else None


def rank(e: Eval, side: chess.Color) -> tuple[float, int]:
    """To sort evaluations by how good they are for `side`: of two mates, the shorter is the better one to give."""
    mate, mated = e.mate_for(side), e.mate_for(not side)
    if mate is not None:
        return 101.0, -mate
    if mated is not None:
        return -1.0, mated
    return e.win(side), (e.cp or 0) * (1 if side == chess.WHITE else -1)


def _cp(e: Eval, side: chess.Color) -> int:
    cp = (e.cp or 0) if e.mate is None else 10_000 if e.winner == chess.WHITE else -10_000
    return cp if side == chess.WHITE else -cp


def _is_threat(after: Eval, now: Eval, first: Sequence[Eval], side: chess.Color) -> bool:
    mate, had = after.mate_for(side), now.mate_for(side)
    if mate is not None and (had is None or mate <= had - 2):  # a free move alone makes a mate one shorter
        return True
    enough = len(first) == THREAT_LINES
    before = now.win(side)
    free = max(0.0, first[-1].win(side) - before) if enough else 0.0
    if after.win(side) - before - min(free, max(FREE_MOVE, LEVEL - before)) >= THREAT_GAIN:
        return True
    if not enough or mate is not None:
        return False
    cp = max(_cp(now, side), _cp(first[2], side))
    return abs(cp) >= DECIDED and _cp(after, side) - cp >= DECIDED_GAIN * abs(cp)


def threats(
    other: chess.Board,
    now: Eval,
    first: Sequence[Eval],
    evals: dict[chess.Move, Eval],
    policy: Sequence[tuple[chess.Move, float]],
) -> list[dict]:
    """The moves at `other` (see `passed`) that win something over `now`, the position as it is, beyond what any free
    move does, and that Stockfish finds good or Maia-3 expects (`expected`). `first`: the `THREAT_LINES` best, or fewer
    if there are no more. `evals`: best first; it need not have every move."""
    side = other.turn
    found = {other.uci(m, chess960=True): e for m, e in evals.items()}
    likeliest = {other.uci(m, chess960=True) for m in likely(policy)}
    out = []
    for j in judge(other, evals, policy):
        after, expected = found[j["uci"]], j["uci"] in likeliest
        if not (expected or j["nag"] in GOOD) or not _is_threat(after, now, first, side):
            continue
        j["info"].pop("sf", None)
        info = {**j["info"], "gain": round(after.win(side) - now.win(side), 1)}
        if after.mate is None and now.mate is None:
            info["pawns"] = round((_cp(after, side) - _cp(now, side)) / 100, 1)
        out.append({**j, "expected": expected, "info": info})
    return out


def game_ratings(headers: chess.pgn.Headers, source: str, time_class: str = "") -> dict[chess.Color, int]:
    def one(tag: str, other: str) -> int:
        for value in (headers.get(tag, ""), headers.get(other, "")):
            if value.isdigit() and int(value) > 0:
                return round(ratings.convert(int(value), source, ratings.LICHESS, time_class))
        return pgnfiles.DEFAULT_RATING

    return {chess.WHITE: one("WhiteElo", "BlackElo"), chess.BLACK: one("BlackElo", "WhiteElo")}


def find(game: chess.pgn.Game, path: Sequence[str]) -> chess.pgn.GameNode:
    node: chess.pgn.GameNode = game
    for uci in path:
        node = node.variation(node.board().parse_uci(uci))  # the card writes castling as king takes rook
    return node


def time_class(headers: chess.pgn.Headers, source: str) -> str:
    """The time class of an annotated game, whose file has only the time control, and not even that for a game
    downloaded from a site that was played over days."""
    control = headers.get("TimeControl", "")
    if source in ratings.SITES and control in ("", "?"):
        return "correspondence"
    found = pgn.time_class(control)
    # Rapid starts at 8 minutes on Lichess, and at 10 on Chess.com.
    base, increment = pgn.time_control(control)
    if source == ratings.CHESSCOM and found == "rapid" and base + 40 * increment < 600:
        return "blitz"
    return found


def _scaled(headers: chess.pgn.Headers, source: str) -> tuple[dict[chess.Color, int], reach.Scale]:
    """The players' ratings on Maia-3's scale, and how one of that scale reads where the game was played."""
    played = time_class(headers, source)
    return game_ratings(headers, source, played), lambda r: ratings.convert(r, ratings.LICHESS, source, played)


def found_from(game: chess.pgn.Game, source: str, path: Sequence[str], move: str, maia: Any) -> int:
    """`reach.found_from` for one move of a game annotated before it was kept with the move."""
    board = find(game, path).board()
    elos, scale = _scaled(game.headers, source)
    mine, theirs = elos[board.turn], elos[not board.turn]
    wanted = board.parse_uci(move)
    return reach.found_from(lambda r: maia.policy(board, r, theirs), [wanted], mine, scale)[wanted]


def set_comment(game: chess.pgn.Game, path: Sequence[str], text: str) -> None:
    node = find(game, path)
    node.comment = moveinfo.with_text(node.comment, text)


def judge(board: chess.Board, evals: dict[chess.Move, Eval], policy: Sequence[tuple[chess.Move, float]]) -> list[dict]:
    """Every move of a live search at `board`, best first: what the card draws. `evals`: best first."""
    if not evals:
        return []
    mover = board.turn
    best_move, best = next(iter(evals.items()))
    holding = {m for m, e in evals.items() if nags.holds(best, e, mover)}
    if len(holding) == board.legal_moves.count():
        holding = set()
    only = holding == {best_move} and nags.is_only(best, [e for m, e in evals.items() if m != best_move], mover)
    ranked = {m: (rank, p) for rank, (m, p) in enumerate(policy, start=1)}
    out = []
    for sf, (move, ev) in enumerate(evals.items(), start=1):
        rank, p = ranked.get(move, (0, 0.0))
        nag = 0
        if len(evals) > 1:
            nag = nags.refined(best, ev, mover, good=move in holding, only=only, probability=p, trap=0.0)
        out.append(
            {
                "uci": board.uci(move, chess960=True),
                "san": board.san(move),
                "nag": nag,
                "cp": ev.cp,
                "mate": ev.mate,
                "info": {"sf": sf, "loss": round(nags.loss(best, ev, mover), 1), "maia": rank, "p": round(p, 3)},
            }
        )
    return out


class Held:
    """The mistakes of a game that a deeper search finds to hold, as of its latest reading of each: one that a later
    depth takes back is forgotten."""

    def __init__(self, game: chess.pgn.Game, floor: int) -> None:
        """`floor`: the depth of an evaluation that doesn't say."""
        self._annotated = {n.ply(): n.eval_depth() or floor for n in game.mainline()}
        self._found: dict[int, tuple[int, int, bool]] = {}

    def note(self, ply: int, depth: int, nag: int | None, mate: bool) -> None:
        """`nag`: the move's new mark, None when it doesn't hold. `mate`: the position is a forced mate, which is
        searched no deeper than `MATE_SETTLED`."""
        if nag is None:
            self._found.pop(ply, None)
            return
        wanted = min(DEEP, max(MATE_SETTLED, self._annotated.get(ply, 0) + STEP))
        self._found[ply] = (depth, nag, depth >= wanted or (mate and depth >= MATE_SETTLED))

    def settled(self) -> dict[int, tuple[int, int]]:
        """Ply → (depth, new mark) of those searched enough deeper than the annotation to go by."""
        return {ply: (depth, nag) for ply, (depth, nag, enough) in self._found.items() if enough}


def in_game(node: chess.pgn.GameNode) -> bool:
    """Whether a move was played in the game from the position after `node`."""
    line = pgnfiles.played(node.game())
    return node.is_mainline() and bool(line) and node.ply() < line[-1].ply()


def refresh(
    node: chess.pgn.GameNode,
    evals: dict[chess.Move, Eval],
    judged: list[dict],
    mainline: bool,
    depth: int,
    floor: int,
    held: Held | None = None,
) -> None:
    """Put the evaluations and marks of a search to `depth` on the moves under `node` that were searched less deep
    (`floor`: the depth of an evaluation that doesn't say). A move of the game itself keeps its mark when the new one
    would make it a mistake, or stop it being one: the cards hang off those. Whether a mistake of the game holds goes
    to `held`, for `clear`. Not where the game's history may change what a move is worth (a repetition, or the 50-move
    rule drawing near), which a search of the same position reached otherwise doesn't see."""
    board = node.board()
    by_uci = {j["uci"]: j for j in judged}
    best = next(iter(evals.values()), None)
    for child in node.variations:
        deeper = depth > (child.eval_depth() or floor)
        if child.eval() is not None and not deeper:
            continue
        found = by_uci.get(board.uci(child.move, chess960=True))
        old = nags.of(child.nags)
        of_game = mainline and child.is_main_variation()
        if of_game and old in nags.BAD and deeper and held is not None and best is not None:
            # A move that is no longer among the search's lines is not known to hold.
            holds = found and nags.holds(best, evals[child.move], board.turn) and _plain(child)
            held.note(child.ply(), depth, found["nag"] if holds else None, best.mate is not None)
        if not found:
            continue
        new = found["nag"]
        if old == nags.INTERESTING and new not in nags.BAD:
            new = old
        if not of_game or (old in nags.BAD) == (new in nags.BAD):
            child.nags = nags.replaced(child.nags, new)
        _score(child, evals[child.move].pov(), depth)
        kept = {k: v for k, v in moveinfo.read(child.comment).items() if k in ("wdl", "why", "from", "gap")}
        child.comment = moveinfo.put(child.comment, {**found["info"], **kept})


def clear(node: chess.pgn.ChildNode, scored: chess.pgn.ChildNode, depth: int, nag: int) -> None:
    """The mistake at `node` holds, says a search to `depth`: it gets the mark `nag`, and loses what its comment said
    of it as a mistake. `scored`: the same move with the evaluations of that search."""
    node.nags = nags.replaced(node.nags, nag)
    said = comments.without_error(moveinfo.words(node.comment))
    text = f"A deeper search (depth {depth}) finds that this move holds. {said}".strip()
    node.comment = moveinfo.with_text(node.comment, text)
    _score(node, scored.eval(), scored.eval_depth())
    info = moveinfo.read(scored.comment)
    if info:
        node.comment = moveinfo.put(node.comment, info)
    node.comment = moveinfo.now_holds(node.comment, node.move, nag, info.get("p", 0.0))
    node.comment = moveinfo.put_held(node.comment, depth)


def _score(node: chess.pgn.ChildNode, score: chess.engine.PovScore | None, depth: int | None) -> None:
    if score is not None:
        clock = node.clock()
        node.set_eval(score, depth)
        node.set_clock(clock)


def _plain(node: chess.pgn.ChildNode) -> bool:
    """Whether what the move is worth hangs on the position alone, not on how the game got there."""
    before, after = node.parent.board(), node.board()
    return not (before.is_repetition(2) or after.is_repetition(2)) and after.halfmove_clock < HALFMOVES_SAFE


def grow(game: chess.pgn.Game, path: Sequence[str], action: str, move: str, tree: Annotator) -> list[str]:
    """Do `action` at the node that the UCI moves of `path` lead to. Returns the path of the node to show."""
    node = find(game, path)
    line = pgnfiles.played(game)
    if line and node is line[-1]:  # what is added here follows it in the file, as if it had been played
        node.comment = moveinfo.put_end(node.comment)
    if action == "auto":  # a position nothing is known about: Stockfish's ! moves and Maia-3's likely moves
        tree.add_best(node)
        tree.add_replies(node)
    elif action == "move":
        tree.explain([tree.add_move(node, node.board().parse_uci(move))])
        return [*path, move]
    elif action == "explain":  # `move`: one or more moves of the position, space separated; the view stays
        tree.explain([tree.add_move(node, node.board().parse_uci(m)) for m in move.split()])
    else:
        raise ValueError(f"unknown action {action!r}")
    return list(path)


def expand(
    game: chess.pgn.Game,
    source: str,
    path: Sequence[str],
    action: str,
    move: str,
    opts: Options,
    engine: Any = None,
    cancel: threading.Event | None = None,
) -> list[str]:
    """`grow`, with Maia-3 opened for it, and Stockfish unless `engine` is one. Returns the path to show. Raises
    `http.Cancelled` at the next search once `cancel` is set."""
    with ExitStack() as stack:
        if engine is None:
            engine = walk.open_engine(opts)
            stack.callback(engine.close)
        maia = walk.open_maia(opts)
        stack.callback(maia.close)
        searcher = Searcher(engine, opts.depth, cancel)
        return grow(game, path, action, move, Annotator(searcher, maia, *_scaled(game.headers, source)))


PLAY_DEPTH = 12  # of the search of every move that marks the moves of a game being played


def assess(board: chess.Board, engine: Any, maia: Any, ratings: dict[chess.Color, int]) -> dict[str, Any]:
    """Every move of `board`, judged, Maia-3's probability for each and its expected score for White: what a game being
    played on a card needs."""
    me = board.turn
    policy = maia.policy(board, ratings[me], ratings[not me])
    infos = engine.analyse(board, chess.engine.Limit(depth=PLAY_DEPTH), multipv=board.legal_moves.count())
    evals = {i["pv"][0]: Eval.of(i["score"]) for i in infos if i.get("pv") and "score" in i}
    return {
        "moves": judge(board, evals, policy),
        "policy": [[board.uci(m, chess960=True), p] for m, p in policy],
        "wdl": moveinfo.outcome(board, maia, ratings),
    }
