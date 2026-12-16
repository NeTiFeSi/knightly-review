"""Grow an annotated game at one place, as the back of a card asks for it."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, ExitStack
from typing import Any

import chess
import chess.pgn

from . import moveinfo, nags, pgnfiles, ratings, walk
from .engine.search import Searcher
from .options import Options
from .tree import Annotator
from .winpct import Eval

ACTIONS = ("move", "explain", "stockfish", "maia")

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


def game_ratings(headers: chess.pgn.Headers, source: str) -> dict[chess.Color, int]:
    def one(tag: str, other: str) -> int:
        for value in (headers.get(tag, ""), headers.get(other, "")):
            if value.isdigit() and int(value) > 0:
                return round(ratings.convert(int(value), source, ratings.LICHESS))
        return pgnfiles.DEFAULT_RATING

    return {chess.WHITE: one("WhiteElo", "BlackElo"), chess.BLACK: one("BlackElo", "WhiteElo")}


def find(game: chess.pgn.Game, path: Sequence[str]) -> chess.pgn.GameNode:
    node: chess.pgn.GameNode = game
    for uci in path:
        node = node.variation(node.board().parse_uci(uci))  # the card writes castling as king takes rook
    return node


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


def refresh(
    node: chess.pgn.GameNode,
    evals: dict[chess.Move, Eval],
    judged: list[dict],
    mainline: bool,
    depth: int,
    floor: int,
) -> None:
    """Put the evaluations and marks of a search to `depth` on the moves under `node` that were searched less deep
    (`floor`: the depth of an evaluation that doesn't say). A move of the game itself keeps its mark when the new one
    would make it a mistake or stop it being one: the cards hang off those."""
    board = node.board()
    by_uci = {j["uci"]: j for j in judged}
    for child in node.variations:
        found = by_uci.get(board.uci(child.move, chess960=True))
        if not found:
            continue
        if child.eval() is not None and depth <= (child.eval_depth() or floor):
            continue
        old = next(iter(child.nags), 0)
        new = found["nag"]
        if old == nags.INTERESTING and new not in nags.BAD:
            new = old
        if not (mainline and child.is_main_variation()) or (old in nags.BAD) == (new in nags.BAD):
            child.nags = {new} - {0}
        ev = evals[child.move]
        clock = child.clock()
        if ev.pov() is not None:
            child.set_eval(ev.pov(), depth)
            child.set_clock(clock)
        kept = {}
        m = moveinfo.read(child.comment)
        for k in ("wdl", "why"):
            if k in m:
                kept[k] = m[k]
        child.comment = moveinfo.put(child.comment, {**found["info"], **kept})


def grow(game: chess.pgn.Game, path: Sequence[str], action: str, move: str, tree: Annotator) -> list[str]:
    """Do `action` at the node that the UCI moves of `path` lead to. Returns the path of the node to show."""
    node = find(game, path)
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


def expand(game: chess.pgn.Game, source: str, path: Sequence[str], action: str, move: str, opts: Options) -> list[str]:
    """`grow`, with Stockfish and Maia-3 opened for it. Returns the path to show."""
    with ExitStack() as stack:
        engine = walk.open_engine(opts)
        stack.callback(engine.close)
        maia = walk.open_maia(opts)
        stack.callback(maia.close)
        return grow(
            game, path, action, move, Annotator(Searcher(engine, opts.depth), maia, game_ratings(game.headers, source))
        )
