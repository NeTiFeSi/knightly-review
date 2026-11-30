"""The explanation of every move of a card (issue #38): `[%why]` text from the five criteria of `pillars.py`.

The accepted group is the positions of the accepted moves' solution trees; the rejected group is the principal
variations of the rejected moves (from the full search at the root: a rejected move has no tree below it). Both
are cut at the same ply (the shallower of the two sources), and a position that is in both groups is dropped.
When that common cut is shallower than `MIN_PLIES` there is no criteria comparison, only a tactic sentence if
the line is tactical. Every position is seen from the side that is to move at the card's root (positive favours
it), so the groups and the moves are on one scale.

Nothing here is calibrated: `why.measure` ranks the criteria by their separation between the groups.
"""

from __future__ import annotations

import chess

from knightly.material import evaluate, material
from knightly.model import CardSpec, Choice
from knightly.select import ACCEPTED
from knightly.pillars import Profile, is_tactical, profile
from knightly.why import Measure, measure, move_text, tactic_text

__all__ = ["MIN_PLIES", "card_texts"]

MIN_PLIES = 4  # below this many plies the criteria say nothing


def _view(board: chess.Board, me: chess.Color, cache: dict[str, Profile]) -> Profile:
    """The profile of `board` from `me`'s side (negated when `me` is not the side to move)."""
    key = board.fen()
    if key not in cache:
        p = profile(board)
        cache[key] = p if board.turn == me else {k: (None if v is None else -v) for k, v in p.items()}
    return cache[key]


def _tree(board: chess.Board, choices: list[Choice], depth: int, out: list[tuple[chess.Board, int]]) -> None:
    """Every position below `choices` (the boards after each move), with its ply from the root."""
    for c in choices:
        b = board.copy(stack=False)
        b.push_uci(c.move)
        out.append((b, depth))
        _tree(b, c.children, depth + 1, out)


def _line(root: chess.Board, moves: tuple[str, ...]) -> list[tuple[chess.Board, int]]:
    """The boards along `moves` from `root`, with their ply (the first move is ply 1)."""
    out = []
    b = root.copy(stack=False)
    for i, uci in enumerate(moves, 1):
        b.push_uci(uci)
        out.append((b.copy(stack=False), i))
    return out


def card_texts(root: chess.Board, card: CardSpec) -> dict[str, str]:
    """The `[%why]` text of each move of `card` (its alternatives and its played move), by UCI. A move whose text
    is empty keeps the card's plain comment. `root` is the position the card's moves are played from."""
    me = root.turn
    cache: dict[str, Profile] = {}
    alts = card.alternatives
    accepted = [c for c in alts if c.nag in ACCEPTED]
    rejected = [c for c in alts if c.nag not in ACCEPTED and c.pv]

    acc_pos: list[tuple[chess.Board, int]] = []
    for c in accepted:
        b = root.copy(stack=False)
        b.push_uci(c.move)
        acc_pos.append((b, 1))
        _tree(b, c.children, 2, acc_pos)
    rej_pos: list[tuple[chess.Board, int]] = []
    for c in rejected:
        rej_pos.extend(_line(root, c.pv))  # the PV starts with the move itself

    # The common cut: the shallower of the two sources, so the groups compare the same depth.
    deepest_acc = max((d for _, d in acc_pos), default=0)
    deepest_rej = max((d for _, d in rej_pos), default=0)
    cut = min(deepest_acc, deepest_rej)
    acc_pos = [(b, d) for b, d in acc_pos if d <= cut]
    rej_pos = [(b, d) for b, d in rej_pos if d <= cut]
    acc_keys = {b.fen() for b, _ in acc_pos}
    rej_keys = {b.fen() for b, _ in rej_pos}
    shared = acc_keys & rej_keys
    acc_profiles = [_view(b, me, cache) for b, _ in acc_pos if b.fen() not in shared]
    rej_profiles = [_view(b, me, cache) for b, _ in rej_pos if b.fen() not in shared]
    m: Measure | None = measure(acc_profiles, rej_profiles) if cut >= MIN_PLIES else None

    # The best move is the first alternative (best first). Its profile is the comparison for the others.
    targets = [card.played, *alts]
    best_profile = None
    if alts:
        best_after = root.copy(stack=False)
        best_after.push_uci(alts[0].move)
        best_profile = _view(best_after, me, cache)

    out: dict[str, str] = {}
    for c in targets:
        after = root.copy(stack=False)
        after.push_uci(c.move)
        static = -material(after, after.turn)
        settled = -evaluate(after)
        mate = None if c.score.mate is None else (c.score.mate if me == chess.WHITE else -c.score.mate)
        if is_tactical(mate is not None, static, settled):
            out[c.move] = tactic_text(settled - static, mate if mate and mate > 0 else None)
        elif m is not None:
            is_best = bool(alts) and c is alts[0]
            out[c.move] = move_text(_view(after, me, cache), m, None if is_best else best_profile)
        else:
            out[c.move] = ""
    return out
