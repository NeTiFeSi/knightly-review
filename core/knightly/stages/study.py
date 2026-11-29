"""The study stage: guess-the-move cards from other players' games (accounts marked "other").

Input: your games and theirs (stage 1). A *spot* is a position you also reach (same position, any move order),
from `study.guess_from_ply` on, where they played a move you never played there. The spots you reach most come
first. Each is judged with the full search: when their move is good (an accepted grade), it becomes a card:

- the PGN is their game up to the position, then their move, tagged `[%kr 1]`, with the other good moves and
  your own moves there as variations (graded, so the back shows how yours compare);
- the line goes on with their game: their opponent's reply (played for you), then their next move while it is
  still good, up to `study.guess_line_moves` of their moves, each with the other good moves beside it;
- the PGN header `KRKind "guess"` tells the card: any good move counts, and the back says which one they played
  (the card setting `guessOnlyGameMove` accepts only theirs).

Output: notes in the outbox, keyed `guess:<player>:<position>` (notes.guess_key), tagged `knightly::guess` and
`knightly::player::<name>`. A judged spot is remembered (`cache.guesses`); a card deleted from the collection
is made again, like a puzzle.
"""

from __future__ import annotations

import io
from collections import Counter, defaultdict
from dataclasses import dataclass

import chess
import chess.pgn

from .. import notes as notes_mod
from .. import openings, phases
from ..cache import fen_key
from ..config import OTHER, Config
from ..model import CardSpec, Choice, Game, NoteSpec
from ..select import ACCEPTED, grade_position
from . import extract


@dataclass
class Spot:
    key: str  # the note key
    fen_key: str
    game: Game  # seen from the player's side (user_is_white: they played White)
    ply: int
    move: str  # what they played (UCI)
    yours: dict[str, int]  # your moves at this position → how often you played them
    reached: int  # how often you reached it

    @property
    def player(self) -> str:
        return self.game.white if self.game.user_is_white else self.game.black


def spots(cfg: Config, cache) -> list[Spot]:
    """The positions to judge, the ones you reach most first (then the earliest)."""
    yours: dict[str, Counter] = defaultdict(Counter)
    for g in extract.games_of(cfg, cache):
        board = chess.Board()
        for u in g.moves:
            if (board.turn == chess.WHITE) == g.user_is_white:
                yours[fen_key(board.fen())][u] += 1
            board.push_uci(u)
    out: dict[str, Spot] = {}
    for g in extract.games_of(cfg, cache, role=OTHER):  # newest first: a spot comes from its newest game
        board = chess.Board()
        for ply, u in enumerate(g.moves):
            if ply >= cfg.study.guess_from_ply and (board.turn == chess.WHITE) == g.user_is_white:
                k = fen_key(board.fen())
                mine = yours.get(k)
                if mine and u not in mine and board.legal_moves.count() > 1:
                    player = g.white if g.user_is_white else g.black
                    key = notes_mod.guess_key(player, board.fen())
                    if key not in out:
                        out[key] = Spot(key, k, g, ply, u, dict(mine), sum(mine.values()))
            board.push_uci(u)
    return sorted(out.values(), key=lambda s: (-s.reached, s.ply, s.key))


def _graded_choices(board: chess.Board, an, cfg: Config, keep: set[str]) -> tuple[dict[str, Choice], list[str]]:
    """Every move graded (move → Choice), and the accepted ones, best first. `keep`: moves listed even when bad."""
    graded, by_move = grade_position(board, an, cfg)
    choices = {g.move: Choice(move=g.move, nag=g.nag, score=by_move[g.move].score) for g in graded}
    good = [g.move for g in sorted(graded, key=lambda g: g.loss) if g.nag in ACCEPTED]
    return {m: c for m, c in choices.items() if m in good or m in keep}, good


def build(spot: Spot, an, cfg: Config) -> NoteSpec | None:
    """The note of `spot`, or None when their move is no good move."""
    g = spot.game
    board = chess.Board()
    for u in g.moves[: spot.ply]:
        board.push_uci(u)
    choices, good = _graded_choices(board, an, cfg, {spot.move, *spot.yours})
    if spot.move not in good:
        return None
    first = choices[spot.move]
    first.tag = 1
    alternatives = [choices[m] for m in good if m != spot.move] + [
        choices[m] for m in spot.yours if m in choices and m not in good
    ]
    # The line: their opponent's reply, then their next move while it is good.
    node, b = first, board.copy(stack=False)
    b.push_uci(spot.move)
    ply = spot.ply + 1
    for _ in range(cfg.study.guess_line_moves - 1):
        if ply + 1 >= len(g.moves) or b.is_game_over():
            break
        reply = g.moves[ply]
        b.push_uci(reply)
        if b.is_game_over():
            break
        nxt = g.moves[ply + 1]
        cs, ok = _graded_choices(b, an, cfg, {nxt})
        if nxt not in ok:
            break
        best = cs[ok[0]].score
        node.children = [Choice(move=reply, nag=0, score=best), *node.children]
        node = node.children[0]
        node.children = [cs[nxt]] + [cs[m] for m in ok if m != nxt]
        node = node.children[0]
        b.push_uci(nxt)
        ply += 2
    card = CardSpec(fen_key=spot.fen_key, ply=spot.ply, played=first, alternatives=alternatives, loss=0.0)
    pgn = notes_mod._puzzle_pgn(g, [], card, cfg.annotate.inaccuracy, {}, kind="guess").strip()
    return NoteSpec(
        key=spot.key,
        pgn=pgn,
        cards=notes_mod.clozes([1]),
        notes=_notes(spot),
        tags=_tags(spot),
        card_ids={spot.fen_key: 1},
        new_cards=1,
    )


def _notes(spot: Spot) -> str:
    g = spot.game
    color = "White" if g.user_is_white else "Black"
    head = " · ".join(p for p in (f"{spot.player}'s move, with {color}", notes_mod._game_link(g)) if p)
    board = chess.Board()
    for u in spot.game.moves[: spot.ply]:
        board.push_uci(u)
    mine = ", ".join(
        f"{board.san(chess.Move.from_uci(m))} ({n}×)" for m, n in sorted(spot.yours.items(), key=lambda x: -x[1])
    )
    return f"{head}<br>You played here: {mine}"


def _tags(spot: Spot) -> list[str]:
    g = spot.game
    t = {
        "guess",
        f"player::{openings.slug(spot.player)}",
        f"phase::{phases.phase_at(phases.divide(g.moves), spot.ply)}",
        f"site::{g.source}",
        f"opening::{openings.slug(openings.family(openings.classify(g.moves)[1]))}",
    }
    if g.time_class:
        t.add(f"time::{g.time_class}")
    return [notes_mod.NOTE_TAG, notes_mod.note_key_tag(spot.key)] + [f"{notes_mod.NOTE_TAG}::{x}" for x in sorted(t)]


def first_move_san(pgn: str) -> str:
    """The tagged move of a guess note, in SAN (tests, reports)."""
    game = chess.pgn.read_game(io.StringIO(pgn))
    for node in game.mainline() if game else []:
        if "[%kr 1]" in node.comment:
            return node.san()
    return ""
