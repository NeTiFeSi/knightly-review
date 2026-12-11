"""The sentences of an explanation (issues #78 and #96): only facts a player can check on the engine's line.

`explain.py` reads the facts off the lines; this module turns them into fixed sentences, so the same facts always
give the same text:

- material: the pieces a move wins or loses once the captures after it are over (told as a tactic when the count
  moves by a minor piece against the static one), or a few moves on along the best move's line, a recapture, or
  the mate it gives or allows;
- a reply: the opponent's answer in the move's own line, when it wins material or attacks a piece (not a pawn) that
  cannot stay (undefended, or attacked by a cheaper piece); a check is told only along with one of these;
- a motif: the best move's, from the tagger.
- the captures of a move's line one by one, the fork a move makes, the best move's gain a move misses, and how the
  played move changed the game (from the engine's WDL: "The game was a draw; now you are losing").

Material is named in pieces ("a knight down", "wins 2 pawns"), never in points. A motif name comes from the
tagger (`cook.py`, via `motifs.py`) only. No engine words ("eval", "win rate") in a fact: a move with no fact
gets, in `explain.card_texts`, the win rate it keeps or loses and the engine's line instead.
"""

from __future__ import annotations

import chess

from .material import VALUES
from .pillars import PIECES

__all__ = [
    "MOTIFS",
    "captures_text",
    "fork_text",
    "gain_text",
    "misses_text",
    "motif_text",
    "pieces_text",
    "positional_text",
    "recapture_text",
    "reply_text",
    "state_text",
    "tactic_text",
]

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


def _count(won: dict[int, int], lost: dict[int, int]) -> str:
    """ "wins a rook", "loses a knight", or both sides as one trade: "loses a knight for a pawn"."""
    w, l = pieces_text(won), pieces_text(lost)
    if w and l:
        net = sum(VALUES[pt] * n for pt, n in won.items()) - sum(VALUES[pt] * n for pt, n in lost.items())
        if net > 0:
            return f"wins {w} for {l}"
        if net < 0:
            return f"loses {l} for {w}"
        return f"trades {l} for {w}"
    return f"wins {w}" if w else f"loses {l}" if l else ""


def captures_text(san: str, steps: list[tuple[str, bool, int]]) -> str:
    """The captures that follow `san` in its line: (move, by the opponent, piece type taken), in order."""
    said = [f"{move} takes {'your ' if theirs else 'a '}{_NAMES[pt]}" for move, theirs, pt in steps]
    return f"After {san}, {_and(said)}."


def misses_text(san: str, best_san: str, best: str) -> str:
    """A move that is not the best one, when the best one wins: `best` is the best move's sentence (starting with
    `best_san`, or with "After the exchanges, " and then it)."""
    later = best.startswith("After the exchanges, ")
    rest = best.removeprefix("After the exchanges, ").removeprefix(f"{best_san} ").rstrip(".")
    count, colon, fork = rest.partition(": ")
    return f"{san} misses {best_san}, which {count}{' after the exchanges' if later else ''}{colon}{fork}."


def fork_text(targets: list[tuple[int, str]]) -> str:
    """The pieces one piece attacks at once (type, square; the king named without one): "it forks the king and
    the knight on d7"."""
    if len({pt for pt, _ in targets}) == 1 and targets[0][0] != chess.KING:
        return f"it forks the {_NAMES[targets[0][0]]}s on {_and([sq for _, sq in targets])}"
    named = [f"the {_NAMES[pt]}" if pt == chess.KING else f"the {_NAMES[pt]} on {sq}" for pt, sq in targets]
    return f"it forks {_and(named)}"


_BEFORE = {
    "winning": "You were winning",
    "better": "You were better",
    "draw": "The game was a draw",
    "level": "The game was level",
    "worse": "You were worse",
    "losing": "You were losing",
}
_AFTER = {
    "winning": "you are winning",
    "better": "you are better",
    "draw": "it is a draw",
    "level": "it is level",
    "worse": "you are worse",
    "losing": "you are losing",
}


def positional_text(san: str, kind: str, piece_type: int = 0, *, file: str = "", square: str = "") -> str:
    """A plain fact of what a quiet move does: castles, develops a minor piece, puts a rook on an open (or half-open)
    file, puts a knight in the center, pushes a passed pawn."""
    if kind == "castle":
        return f"{san} castles your king."
    if kind == "develop":
        return f"{san} develops your {_NAMES[piece_type]}."
    if kind in ("open", "half-open"):
        return f"{san} puts your rook on the {kind} {file}-file."
    if kind == "center":
        return f"{san} puts your {_NAMES[piece_type]} in the center."
    if kind == "promote":
        return f"{san} promotes your pawn to a {_NAMES[piece_type]}."
    if kind == "passed":
        return f"{san} pushes your passed pawn to {square}."
    raise ValueError(kind)


def state_text(before: str, after: str) -> str:
    """How the game stood before a move and after it (`_BEFORE`'s words): "The game was a draw; now you are
    losing"."""
    return f"{_BEFORE[before]}; now {_AFTER[after]}."


def pieces_text(by_type: dict[int, int]) -> str:
    """Some pieces, most valuable first: {knight: 1, pawn: 2} → "a knight and 2 pawns". Empty for none."""
    items = [_piece(by_type[pt], pt) for pt in PIECES if by_type.get(pt, 0) > 0]
    return _and(items) if items else ""


def tactic_text(san: str, won: dict[int, int], lost: dict[int, int], mate: int | None = None) -> str:
    """The sentence of a tactical line. `won`/`lost`: the pieces the mover takes and gives up once the captures are
    over (counted from before its move). `mate`: the line's forced mate from the mover's side."""
    if mate is not None:
        if mate > 0:
            return f"{san} mates in {mate}."
        return f"After {san} you are mated in {-mate}."
    count = _count(won, lost)
    return f"{san} {count}." if count else ""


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
    count = _count(won, lost)
    return f"{'After the exchanges, ' if exchanges else ''}{san} {count}." if count else ""


def recapture_text(san: str, square: str) -> str:
    """A move that takes back the piece that has just taken on `square`."""
    return f"{san} recaptures on {square}."


def motif_text(motif: str) -> str:
    """The sentence naming the best move's motif, when it is one the card names."""
    words = MOTIFS.get(motif)
    return f"The idea: {words}." if words else ""
