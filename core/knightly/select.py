"""Whether a position is a puzzle, and how every candidate move on its card is graded.

All judgements use the engine's own win/draw/loss estimate (WDL), as expected
score in percent: wins + draws / 2. A move's *loss* is how far its expected
score falls below the best move's.

Grading (NAGs) of the candidate moves at a puzzle position:

- A **good move** loses at most `cfg.annotate.good_move` points. A move that loses
  more but less than `cfg.annotate.inaccuracy` is normal play: no NAG (0). It isn't an
  accepted answer by default; played at a puzzle position it still makes the puzzle (it lost
  more than `cfg.select.min_loss`).
- A **sacrifice** gives up material in the short term while an alternative
  keeps more: once the captures after the move are over (material.py, not Stockfish), the side that moved
  has at least `cfg.annotate.sacrifice_points` of material (1/3/3/5/9) less than it has now, and at least
  that much less than the legal move that keeps the most.
- In a **forced mate** (the best move mates by force), only moves that keep a
  forced mate count as good; a move that gives it up is ?! at best, even when
  the engine still calls the position won. How fast the mate is doesn't matter
  here (the card's `strictMate` setting asks for the fastest).

| NAG | When |
|---|---|
| !! ($3) | the only good move (with more than one legal move), and a sacrifice |
| □  ($8) | the only good move, not a sacrifice (a "singular move") |
| !? ($5) | a good move and a sacrifice, while another move is good too |
| !  ($1) | any other good move |
| (none)  | loses more than a good move but less than `cfg.annotate.inaccuracy` (5) points |
| ?! ($6) | loses `cfg.annotate.inaccuracy` to 10 points |
| ?  ($2) | loses 10 to 20 points |
| ?? ($4) | loses more than 20 points |

!!, □, !? and ! count as correct answers on the card (its default acceptNags).

A puzzle needs a **clear answer** (`cfg.select.clear_gap`, 10): no move other than the played one loses more
than a good move but less than the gap. Near the good-move line the grades change from one depth (or engine) to
the next; with the gap, what the card teaches doesn't (#93: depth 13 against 20).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

import chess

from . import motifs as motifs_mod
from .cache import fen_key
from .config import Config
from .material import material
from .model import CardSpec, Choice, Eval, Game, Line, NoWdl

NEUTRAL = 0  # no NAG
GOOD, MISTAKE, BRILLIANT, BLUNDER, INTERESTING, DUBIOUS, SINGULAR = 1, 2, 3, 4, 5, 6, 8
ACCEPTED = (BRILLIANT, SINGULAR, INTERESTING, GOOD)
NAG_SYMBOL = {1: "!", 2: "?", 3: "!!", 4: "??", 5: "!?", 6: "?!", 8: "□"}


@dataclass
class Graded:
    move: str
    loss: float  # expected-score points below the best move
    material: int  # short-term material balance along the line
    nag: int = 0
    mate: int | None = None  # forced mate in this many moves, from the mover's side (negative: getting mated)


def grade(
    moves: list[Graded], legal_moves: int, cfg: Config, current: int = 0, most: int | None = None
) -> list[Graded]:
    """Set each move's NAG (see the module docstring).

    `moves` are the analysed lines of one position; `current` is the material balance
    there now, from the side to move; `most` the material the legal move that keeps the most keeps
    (default: the most of `moves`).
    """
    if not moves:
        return moves
    most = max(m.material for m in moves) if most is None else most
    mating = any(m.mate is not None and m.mate > 0 for m in moves)

    def is_good(m: Graded) -> bool:
        if mating:  # a forced mate on the board: only moves that keep one
            return m.mate is not None and m.mate > 0
        return m.loss <= cfg.annotate.good_move

    good = [m for m in moves if is_good(m)]
    for m in moves:
        if not is_good(m):
            if m.loss <= 10:
                m.nag = DUBIOUS if m.loss >= cfg.annotate.inaccuracy or mating else NEUTRAL
            else:
                m.nag = MISTAKE if m.loss <= 20 else BLUNDER
            continue
        sacrifice = m.material <= min(current, most) - cfg.annotate.sacrifice_points
        if len(good) == 1 and legal_moves > 1:
            m.nag = BRILLIANT if sacrifice else SINGULAR
        elif sacrifice and len(good) > 1:
            m.nag = INTERESTING
        else:
            m.nag = GOOD
    return moves


def quick_nag(loss: float, inaccuracy: float) -> int:
    """NAG of a move from how much win rate it lost against the position before it (no alternatives needed).

    Only the bad grades can be told this way (?!, ?, ??, as in `grade`); good moves (!, !!, □, !?) need the
    other candidate moves analysed, so they only exist on puzzle cards.
    """
    if loss <= 10:
        return DUBIOUS if loss >= inaccuracy else NEUTRAL
    return MISTAKE if loss <= 20 else BLUNDER


GAME_LINES = 2  # lines of a cheap grade: enough to tell an only good move (the second line is worse) apart


def game_nags(
    game: Game, analyser, cfg: Config, skip: Iterable[int] = (), progress: Callable[[int, int], None] | None = None
) -> dict[int, int]:
    """NAG of the played move at each ply of `game` that has one, graded like a puzzle position's moves.

    Plies in `skip` (the puzzle cards, graded in full there) and positions with a single legal move are left
    out. A plain good move (!) is not marked: nearly every move would be. !!, □ and !? and the bad grades are.
    A position that has a full search already is graded from it; every other one gets the cheap grade
    (`grade_cheap`: the top `GAME_LINES` lines and the played move, at the scan depth).
    `progress(done, total)` is called before each position.
    """
    skip = set(skip)
    out: dict[int, int] = {}
    board = chess.Board()
    for ply, u in enumerate(game.moves):
        if progress:
            progress(ply, len(game.moves))
        if ply not in skip and not board.is_game_over() and board.legal_moves.count() > 1:
            if analyser.cached(board) is not None:
                graded, _ = grade_position(board, analyser, cfg)
                played = next((g for g in graded if g.move == u), None)
            else:
                played = grade_cheap(board, u, analyser, cfg)
            if played is not None and played.nag not in (NEUTRAL, GOOD):
                out[ply] = played.nag
        board.push_uci(u)
    return out


def _graded(board: chess.Board, by_move: dict[str, Line], cfg: Config, analyser) -> list[Graded]:
    """The moves of `by_move` graded against the best of them. The material each keeps comes from the material
    engine (material.py, through `analyser.material`, which caches it), which values every legal move, so a
    sacrifice is told against all of them."""
    white = board.turn == chess.WHITE
    best = max(l.score.win_pct(white) for l in by_move.values())
    kept = analyser.material(board)
    graded = [
        Graded(
            m,
            max(0.0, best - l.score.win_pct(white)),
            kept[m],
            mate=None if l.score.mate is None else (l.score.mate if white else -l.score.mate),
        )
        for m, l in by_move.items()
    ]
    return grade(graded, board.legal_moves.count(), cfg, material(board, board.turn), max(kept.values()))


def grade_position(board: chess.Board, analyser, cfg: Config) -> tuple[list[Graded], dict[str, Line]]:
    """Every legal move of `board` graded, from the analyser's one full search of it (`analyser.evaluate`)."""
    return grade_eval(board, analyser.evaluate(board), analyser, cfg)


def grade_eval(board: chess.Board, ev: Eval, analyser, cfg: Config) -> tuple[list[Graded], dict[str, Line]]:
    """Every move of a full search `ev` of `board` graded (`grade_position` once the search is done; the analyser
    gives the material each move keeps)."""
    by_move = {l.moves[0]: l for l in ev.lines if l.moves}
    if not by_move:
        return [], {}
    return _graded(board, by_move, cfg, analyser), by_move


def grade_cheap(board: chess.Board, move: str, analyser, cfg: Config) -> Graded | None:
    """The grade of `move` from a cheap look: the `GAME_LINES` best lines at the scan depth, and the line of
    `move` itself when it is not among them. Every move not listed is worse than the second line, so two lines
    tell whether `move` is the only good move (□, !!) or one of several (!, !?) as the full search does; the
    material each move keeps comes from the material engine, which looks at every legal move."""
    by_move = {l.moves[0]: l for l in analyser.top(board, GAME_LINES).lines if l.moves}
    if move not in by_move:
        _, lines = analyser.scan(board, [move])
        if move not in lines:
            return None
        by_move[move] = lines[move]
    return next((g for g in _graded(board, by_move, cfg, analyser) if g.move == move), None)


def decided(board: chess.Board, by_move: dict[str, Line]) -> bool | None:
    """Whether no move can change the result for the side to move: True when after every move it wins
    more than half the time (WDL), False when after every move it loses more than half the time, None
    otherwise. Draws count for neither, so a drawish position is never decided. Positions with a forced
    mate in any line are never decided."""
    if not by_move or any(l.score.mate is not None for l in by_move.values()):
        return None
    white = board.turn == chess.WHITE
    wdls = [l.score.wdl for l in by_move.values()]
    if any(w is None for w in wdls):
        raise NoWdl("score has no WDL")
    if all(2 * (w if white else l) > w + d + l for w, d, l in wdls):
        return True
    if all(2 * (l if white else w) > w + d + l for w, d, l in wdls):
        return False
    return None


def decided_text(board: chess.Board, verdict: bool) -> str:
    """'The game is decided: White is winning.' for a `decided` verdict."""
    winner = board.turn if verdict else not board.turn
    return f"The game is decided: {chess.COLOR_NAMES[winner].capitalize()} is winning."


def _choices(
    graded: list[Graded], by_move: dict[str, Line], cfg: Config, played: str | None = None
) -> tuple[Choice | None, list[Choice]]:
    """The graded moves as the card's choices: (the played move's, the others best first)."""
    others: list[Choice] = []
    played_choice = None
    for g in sorted(graded, key=lambda g: g.loss):
        line = by_move[g.move]
        ch = Choice(move=g.move, nag=g.nag, score=line.score, pv=tuple(line.moves))
        if g.move == played:
            played_choice = ch
        else:
            others.append(ch)
    return played_choice, others


def build_card(
    board: chess.Board,
    ply: int,
    played: str,
    analyser,
    cfg: Config,
    opponent: str = "",
    min_loss: float | None = None,
    tag_motifs: bool = True,
) -> CardSpec | None:
    """Deep-analyse the puzzle position and grade its candidate moves.

    None when the position isn't a fair puzzle: only one legal move, or the deep look says the
    played move wasn't a mistake (it lost no more than `min_loss`, else `cfg.select.min_loss`), or it counts as a correct answer, or no other
    move is a correct answer, or the answer isn't clear (`clear`), or no move can change the result (`decided`). `opponent` is the name of the
    player who made the move when it wasn't the user (an opponent-mistake card).
    `tag_motifs=False` skips the motif tagging (when only asking whether the position makes a card).
    """
    if board.legal_moves.count() < 2:
        return None
    graded, by_move = grade_position(board, analyser, cfg)
    if not graded:
        return None
    if decided(board, by_move) is not None:  # no move can change the result: nothing to learn here
        return None
    g_played = next(g for g in graded if g.move == played)
    threshold = cfg.select.min_loss if min_loss is None else min_loss
    if g_played.loss <= threshold or g_played.nag in ACCEPTED:
        return None
    if not clear(graded, cfg, played):
        return None
    played_choice, choices = _choices(graded, by_move, cfg, played)
    assert played_choice is not None
    if not any(c.nag in ACCEPTED for c in choices):
        return None
    best_line = by_move[choices[0].move]
    sc = best_line.score
    cp = motifs_mod.MATE_CP * (1 if sc.mate > 0 else -1) if sc.mate is not None else (sc.cp or 0)
    if board.turn == chess.BLACK:
        cp = -cp
    found = (
        []
        if not tag_motifs
        else motifs_mod.detect(board, best_line.moves, cp, choices[0].nag in (BRILLIANT, INTERESTING))
    )
    best_san = board.san(chess.Move.from_uci(choices[0].move))
    played_san = board.san(chess.Move.from_uci(played))
    cost = f"losing {g_played.loss:.0f}% win rate"
    if opponent:
        comment = f"{opponent} played {played_san} here, {cost}. {best_san} was best."
    else:
        comment = f"{played_san} loses {g_played.loss:.0f}% win rate. {best_san} was best."
    return CardSpec(
        fen_key=fen_key(board.fen()),
        ply=ply,
        played=played_choice,
        alternatives=choices,
        loss=g_played.loss,
        comment=comment,
        mine=not opponent,
        motifs=found,
        mate=choices[0].nag in ACCEPTED and _mates(graded, choices[0].move),
    )


def clear(graded: list[Graded], cfg: Config, played: str = "") -> bool:
    """No move (but `played`) loses more than a good move and less than `cfg.select.clear_gap`: the answers
    stand apart from the rest. A forced mate is always clear: the card asks for the mate, and the moves that win
    without it are graded against the mate, not by loss (asking them to stand apart would leave out most mate
    puzzles)."""
    gap = cfg.select.clear_gap
    if not gap or any(g.mate is not None and g.mate > 0 for g in graded):
        return True
    return not any(g.move != played and cfg.annotate.good_move < g.loss < gap for g in graded)


def _mates(graded: list[Graded], move: str) -> bool:
    g = next((g for g in graded if g.move == move), None)
    return g is not None and g.mate is not None and g.mate > 0


def build_punish(
    board: chess.Board, ply: int, played_san: str, analyser, cfg: Config, mine: bool = True
) -> CardSpec | None:
    """The second puzzle of a mistake: `board` is the position after the bad move (`ply` half-moves played),
    and the answer is the best reply. The card's main move is that reply, the other moves are graded as usual.

    None when the game is over there, the reply is forced (nothing to find), the game is decided (no move
    can change the result), or the reply isn't clear (`clear`): the note then has one card.
    """
    if board.is_game_over() or board.legal_moves.count() < 2:
        return None
    graded, by_move = grade_position(board, analyser, cfg)
    if not graded or decided(board, by_move) is not None:  # no move can change the result: no second card
        return None
    if not clear(graded, cfg):  # the reply isn't clear-cut: no second card either
        return None
    best = min(graded, key=lambda g: g.loss).move
    main, others = _choices(graded, by_move, cfg, best)
    assert main is not None
    best_san = board.san(chess.Move.from_uci(best))
    return CardSpec(
        fen_key=fen_key(board.fen()),
        ply=ply,
        played=main,
        alternatives=others,
        loss=0.0,
        comment=f"{played_san} is punished by {best_san}.",
        mine=mine,
        mate=_mates(graded, best),
    )
