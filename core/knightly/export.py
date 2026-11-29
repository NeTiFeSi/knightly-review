"""The stored games, written out as PGN: one file per account, and one for the games of the PGN inputs.

With `annotate.export_annotations`, each move the annotate stage covered gets its grade (?!, ?, ?? from how much
win rate it lost; the good grades need every move searched, so only puzzle cards have them) and the evaluation
after it, `[%eval 0.35,14]` or `[%eval #-3,14]` from White's side with the depth of the search it comes from, as
Lichess and ChessBase read it."""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.pgn

from .cache import fen_key
from .config import ME, SITES, Config, Extract
from .model import Game, Score
from .select import NEUTRAL, quick_nag

Notes = dict[int, tuple[int, str]]  # ply → (NAG or 0, evaluation after the move)

SITE_NAMES = {"lichess": "Lichess", "chesscom": "Chess.com", "pgn": "PGN"}


def _clk(seconds: float) -> str:
    s = max(0.0, seconds)
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    return f"{int(h)}:{int(m):02d}:{sec:04.1f}" if sec % 1 else f"{int(h)}:{int(m):02d}:{int(sec):02d}"


def game_pgn(g: Game, notes: Notes | None = None) -> str:
    pg = chess.pgn.Game()
    h = pg.headers
    h["Event"] = g.event or f"{SITE_NAMES.get(g.source, g.source)} game"
    h["Site"] = g.url or "?"
    h["Date"] = time.strftime("%Y.%m.%d", time.gmtime(g.end_ts)) if g.end_ts else "????.??.??"
    h["White"] = g.white or "?"
    h["Black"] = g.black or "?"
    h["Result"] = g.result
    if g.white_elo:
        h["WhiteElo"] = g.white_elo
    if g.black_elo:
        h["BlackElo"] = g.black_elo
    if g.clock_start:
        h["TimeControl"] = f"{g.clock_start:g}+{g.clock_increment:g}"
    node: chess.pgn.GameNode = pg
    board = chess.Board()
    for uci in g.moves:
        mv = chess.Move.from_uci(uci)
        if not board.is_legal(mv):
            break
        node = node.add_variation(mv)
        nag, ev = (notes or {}).get(board.ply(), (0, ""))
        if nag:
            node.nags.add(nag)
        left = g.clocks[board.ply()] if board.ply() < len(g.clocks) else None
        node.comment = " ".join(
            c for c in (f"[%eval {ev}]" if ev else "", f"[%clk {_clk(left)}]" if left is not None else "") if c
        )
        board.push(mv)
    return str(pg)


@dataclass
class Grade:
    """One move of a game, as the annotate stage judged it."""

    mine: bool  # played by the player the game is followed for
    loss: float  # win rate lost against the best move (points)
    nag: int  # ?!, ?, ?? (0: none; the good grades need the full search)
    score: Score  # the evaluation after the move
    depth: int | None = None  # the depth of the search it comes from


def grades_of(
    g: Game, white: bool, have: dict, inaccuracy: float, sides: tuple[int, int | None] = (1, 0), forced: bool = False
) -> dict[int, Grade]:
    """ply → grade of each move of `g` the annotate stage covered, the game followed for the player on White
    (`white`) or Black. `have`: the annotate stage's table (`cache.annotations()`). `sides`: the table's side codes
    of the player's moves and of their opponent's (None: not annotated); (2, None) for another player's game.
    `forced`: also the moves that were the only legal move (never annotated): no grade, and the evaluation of the
    position they lead to."""
    out: dict[int, Grade] = {}
    board = chess.Board()
    for uci in g.moves:
        mv = chess.Move.from_uci(uci)
        if not board.is_legal(mv):
            break
        turn = board.turn == chess.WHITE
        code = sides[0] if turn == white else sides[1]
        row = have.get((fen_key(board.fen()), board.ply(), code)) if code is not None else None
        line = row[1]["lines"].get(uci) if row else None
        if line is not None:
            score = Score.from_json(line["score"])
            best = Score.from_json(row[1]["best"]["score"])
            loss = max(0.0, best.win_pct(turn) - score.win_pct(turn))
            nag = quick_nag(loss, inaccuracy)
            out[board.ply()] = Grade(turn == white, loss, 0 if nag == NEUTRAL else nag, score, line.get("depth"))
        elif forced and board.legal_moves.count() == 1:  # a forced move: the evaluation after it is the next position's
            after = board.copy(stack=False)
            after.push(mv)
            nxt_code = sides[0] if (not turn) == white else sides[1]
            nxt = have.get((fen_key(after.fen()), board.ply() + 1, nxt_code)) if nxt_code is not None else None
            if nxt is not None:
                b = nxt[1]["best"]
                out[board.ply()] = Grade(turn == white, 0.0, 0, Score.from_json(b["score"]), b.get("depth"))
        board.push(mv)
    return out


def annotations_of(
    g: Game, white: bool, have: dict, inaccuracy: float, sides: tuple[int, int | None] = (1, 0)
) -> Notes:
    """The grade and evaluation of each move of `g` that the annotate stage covered (see `grades_of`)."""
    return {
        ply: (gr.nag, gr.score.pgn() + (f",{gr.depth}" if gr.depth else ""))
        for ply, gr in grades_of(g, white, have, inaccuracy, sides, forced=True).items()
    }


def write(path: Path, games: Iterable[Game], notes: Callable[[Game], Notes | None] = lambda g: None) -> int:
    """Write the games to `path` (replacing it in one step, so a reader never sees half a file); `notes`: the
    annotations of a game."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    n = 0
    with open(tmp, "w", encoding="utf-8") as f:
        for g in games:
            f.write(game_pgn(g, notes(g)) + "\n\n")
            n += 1
    os.replace(tmp, path)
    return n


def _safe(name: str) -> str:
    return re.sub(r"[^\w.-]+", "_", name).strip("_") or "player"


def file_name(source: str, name: str) -> str:
    return f"{source}-{_safe(name)}.pgn"


INPUTS = "pgn-inputs.pgn"


def file_names(ex: Extract) -> list[str]:
    """The files `export_all` writes for these settings."""
    return [file_name(a.source, a.name) for a in ex.accounts] + ([INPUTS] if ex.pgn_paths else [])


def export_all(cache, cfg: Config, folder: str | Path) -> dict[str, int]:
    """Every account's stored games (all of them, whatever the look-back and filters), oldest first, and the
    games read from the PGN inputs, annotated when the settings say so. Returns file name → games written."""
    from .stages.extract import side  # the stages import this module

    ex = cfg.extract
    folder = Path(folder).expanduser()
    have = cache.annotations() if cfg.annotate.export_annotations else {}

    def notes(g: Game) -> Notes | None:
        s = side(g, ex) if have else None
        if s is None:
            return None
        sides = (1, 0) if s[1] == ME else (2, None)  # other players': their moves (study.compare_others)
        return annotations_of(g, s[0], have, cfg.annotate.inaccuracy, sides)

    out: dict[str, int] = {}
    for a in ex.accounts:
        # a name in the PGN inputs is looked for in their games only
        games = cache.games(a.source if a.source in SITES else "pgn", a.name)
        out[file_name(a.source, a.name)] = write(folder / file_name(a.source, a.name), reversed(games), notes)
    if ex.pgn_paths:
        out[INPUTS] = write(folder / INPUTS, reversed(cache.games_from("pgn")), notes)
    return out
