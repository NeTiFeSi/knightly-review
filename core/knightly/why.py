"""The sentences of an explanation (issues #78 and #96): only facts a player can check on the engine's line.

`explain.py` reads the facts off the lines; this module turns them into fixed sentences, so the same facts always
give the same text:

- material: the pieces a move wins or loses once the captures after it are over (told as a tactic when the count
  moves by a minor piece against the static one), a recapture, or the mate it gives or allows;
- a reply: the opponent's answer in the move's own line, when it wins material or attacks a piece (not a pawn) that
  cannot stay (undefended, or attacked by a cheaper piece); a check is told only along with one of these;
- a motif: the best move's, from the tagger.

Material is named in pieces ("a knight down", "wins 2 pawns"), never in points. A motif name comes from the
tagger (`cook.py`, via `motifs.py`) only. No engine words ("eval", "win rate") in a fact: a move with no fact
gets, in `explain.card_texts`, the win rate it keeps or loses and the engine's line instead.
"""

from __future__ import annotations

import chess

from .pillars import PIECES

__all__ = ["MOTIFS", "gain_text", "motif_text", "pieces_text", "recapture_text", "reply_text", "tactic_text"]

_NAMES = {
    chess.KING: "king",
    chess.QUEEN: "queen",
    chess.ROOK: "rook",
    chess.BISHOP: "bishop",
    chess.KNIGHT: "knight",
    chess.PAWN: "pawn",
}

# The tagger's motifs a card names (motifs.py slugs → words), the ones a reader can see on the board. Others
# (quiet move, advanced pawn, kingside attack…) describe the position more than the idea, and are not named.
MOTIFS = {
    "fork": "a fork",
    "skewer": "a skewer",
    "pin": "a pin",
    "discovered-attack": "a discovered attack",
    "double-check": "a double check",
    "trapped-piece": "a trapped piece",
    "promotion": "promotion",
    "under-promotion": "an underpromotion",
    "en-passant": "en passant",
}


def _piece(n: int, piece_type: int) -> str:
    name = _NAMES[piece_type]
    return f"a {name}" if n == 1 else f"{n} {name}s"


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def pieces_text(by_type: dict[int, int]) -> str:
    """Some pieces, most valuable first: {knight: 1, pawn: 2} → "a knight and 2 pawns". Empty for none."""
    items = [_piece(by_type[pt], pt) for pt in PIECES if by_type.get(pt, 0) > 0]
    return _and(items) if items else ""


def tactic_text(san: str, won: dict[int, int], lost: dict[int, int], mate: int | None = None) -> str:
    """The sentence of a tactical line. `won`/`lost`: the pieces the mover takes and gives up once the captures are
    over (counted from before its move). `mate`: the line's forced mate from the mover's side."""
    if mate is not None:
        if mate > 0:
            return f"A tactic decides it: {san} mates in {mate}."
        return f"A tactic decides it: after {san} you are mated in {-mate}."
    parts = []
    if lost_text := pieces_text(lost):
        parts.append(f"loses {lost_text}")
    if won_text := pieces_text(won):
        parts.append(f"wins {won_text}")
    if not parts:
        return ""
    return f"A tactic decides it: after the exchanges {san} {' and '.join(parts)}."


def reply_text(
    san: str, reply: str, *, taken: int | None = None, check: bool = False, attacked: tuple[int, str] | None = None
) -> str:
    """The opponent's answer to `san` in its line: what it takes (`taken`, a piece type), whether it checks, and the
    piece it attacks (`attacked`: piece type and square). Empty when it does none of these."""
    parts = []
    if taken is not None:
        parts.append(f"taking your {_NAMES[taken]}")
    if attacked is not None:
        parts.append(f"attacking your {_NAMES[attacked[0]]} on {attacked[1]}")
    if check and not reply.endswith("#"):
        parts.insert(0, "with check")
    if not parts:
        return ""
    return f"After {san}, the opponent answers {reply}, {_and(parts)}."


def gain_text(san: str, won: dict[int, int], lost: dict[int, int], *, exchanges: bool) -> str:
    """What a move wins and loses (not a tactic: a plain capture, or a piece left to be taken). `exchanges`: captures
    follow the move before the count. Empty when nothing changes hands."""
    parts = []
    if won_text := pieces_text(won):
        parts.append(f"wins {won_text}")
    if lost_text := pieces_text(lost):
        parts.append(f"loses {lost_text}")
    if not parts:
        return ""
    return f"{'After the exchanges, ' if exchanges else ''}{san} {' and '.join(parts)}."


def recapture_text(san: str, square: str) -> str:
    """A move that takes back the piece that has just taken on `square`."""
    return f"{san} recaptures on {square}."


def motif_text(motif: str) -> str:
    """The sentence naming the best move's motif, when it is one the card names."""
    words = MOTIFS.get(motif)
    return f"The idea: {words}." if words else ""
