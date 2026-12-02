"""The `[%why]` text of a card about a forced mate: what each move does to the mate, in plain words.

A card is about a mate in three cases, each told on its own, without the counts of the two-line comparison
(`why.py`):

- attack: some move mates by force. A move that mates is told against the fastest mate; a move that lets the mate
  slip is told by what is left of the win (`outlook`).
- defence: the move played lets the opponent mate by force, and the best move does not. A move that is mated says
  so; a move that avoids the mate says what is left after it.
- lost: every move is mated. The move that holds out longest says so; the others are told against it.

Each move is judged by its own line only: the engine's score after it (a forced mate, or its win/draw/loss
expectation, WDL) and, before that, whether the move ends the game in a draw.
"""

from __future__ import annotations

import chess

from .model import CardSpec, Choice

__all__ = ["CLEAR", "CRUSHING", "WINNING", "card_texts", "outlook"]

CRUSHING = 900  # per mille of wins: a crushing advantage
WINNING = 500  # per mille of losses: the opponent is winning (and, as wins, a plain advantage)
CLEAR = 200  # per mille of wins over losses (or the other way): one side is better


def _mate(c: Choice, root: chess.Board) -> int | None:
    """The forced mate of `c`'s line from the root mover's side (positive: the mover mates)."""
    after = root.copy(stack=False)
    after.push_uci(c.move)
    if after.is_checkmate():
        return 1
    if c.score.mate is None:
        return None
    return c.score.mate if root.turn == chess.WHITE else -c.score.mate


def _draw(root: chess.Board, c: Choice) -> str:
    """Why the game is drawn right after `c` (empty when it goes on). Repetition needs `root`'s move stack."""
    b = root.copy()
    b.push_uci(c.move)
    if b.is_stalemate():
        return "your opponent has no legal move but is not in check (stalemate)"
    if b.is_insufficient_material():
        return "neither side has enough material left to mate"
    if b.is_repetition(3):
        return "the same position appears for the third time"
    if b.is_fifty_moves():
        return "fifty moves passed without a capture or a pawn move"
    return ""


def outlook(c: Choice, root: chess.Board) -> str:
    """What `c`'s line leaves the root mover, by the score after it: "mate", "mated", "drawn", or (by its WDL)
    "crushing", "better", "drawish", "level", "worse", "lost"."""
    mate = _mate(c, root)
    if mate is not None:
        return "mate" if mate > 0 else "mated"
    if _draw(root, c):
        return "drawn"
    if c.score.wdl is None:
        return "level"
    w, d, l = c.score.wdl if root.turn == chess.WHITE else tuple(reversed(c.score.wdl))
    total = (w + d + l) or 1
    w, d, l = 1000 * w / total, 1000 * d / total, 1000 * l / total
    if w >= CRUSHING:
        return "crushing"
    if l >= WINNING:
        return "lost"
    if w >= WINNING or w - l >= CLEAR:
        return "better"
    if l - w >= CLEAR:
        return "worse"
    if d >= w and d >= l:
        return "drawish"
    return "level"


def _san(root: chess.Board, c: Choice) -> str:
    return root.san(chess.Move.from_uci(c.move))


def _mates_in(n: int) -> str:
    return "mate in 1" if n == 1 else f"mate in {n}"


def _reply(root: chess.Board, c: Choice) -> str:
    """The SAN of the opponent's reply in `c`'s line, or empty."""
    if len(c.pv) < 2 or c.pv[0] != c.move:
        return ""
    b = root.copy(stack=False)
    b.push_uci(c.move)
    move = chess.Move.from_uci(c.pv[1])
    return b.san(move) if move in b.legal_moves else ""


_AFTER_LOSING_THE_MATE = {
    "crushing": "you still have a crushing advantage, but no forced win any more: the way to victory is no longer "
    "clear.",
    "better": "you keep the advantage, but the win is no longer certain.",
    "drawish": "your opponent gets real chances to hold the draw.",
    "level": "the game is balanced again: either side can win it.",
    "worse": "your opponent is now the better side.",
    "lost": "your opponent has a winning advantage.",
}

_AFTER_AVOIDING_THE_MATE = {
    "crushing": "and you have a crushing advantage.",
    "better": "and you keep the advantage.",
    "drawish": "and the game heads for a draw.",
    "level": "and the game stays balanced.",
    "worse": "but your opponent is still the better side.",
    "lost": "but your opponent still has a winning advantage.",
}


def _attack(root: chess.Board, moves: list[Choice], mates: dict[str, int | None]) -> dict[str, str]:
    fastest = min(m for m in mates.values() if m is not None and m > 0)
    best = next(c for c in moves if mates[c.move] == fastest)
    best_san = _san(root, best)
    lead = f"{best_san} is checkmate" if fastest == 1 else f"{best_san} forces {_mates_in(fastest)}"
    out: dict[str, str] = {}
    for c in moves:
        san, n = _san(root, c), mates[c.move]
        if n is not None and n > 0:
            if n == 1:
                out[c.move] = f"{san} is checkmate: the game is over."
            elif n == fastest:
                out[c.move] = (
                    f"{san} is the fastest way to win: it forces {_mates_in(n)}, whatever your opponent plays."
                )
            else:
                out[c.move] = (
                    f"{san} still forces mate, but slowly: {_mates_in(n)}, where {lead}. "
                    "The win is not in danger, but the shorter way leaves your opponent fewer chances."
                )
            continue
        if n is not None:  # mated
            them = "your opponent mates in 1" if n == -1 else f"your opponent has a forced {_mates_in(-n)}"
            out[c.move] = f"You had a forced mate ({lead}). After {san} the tables turn: {them}."
            continue
        if reason := _draw(root, c):
            out[c.move] = f"You had a forced mate ({lead}). After {san} the game is a draw: {reason}."
            continue
        out[c.move] = f"You had a forced mate ({lead}). After {san} {_AFTER_LOSING_THE_MATE[outlook(c, root)]}"
    return out


def _defence(root: chess.Board, moves: list[Choice], mates: dict[str, int | None], threat: Choice) -> dict[str, str]:
    threat_san, threat_n = _san(root, threat), -(mates[threat.move] or 0)
    out: dict[str, str] = {}
    for c in moves:
        san, n = _san(root, c), mates[c.move]
        if n is not None and n < 0:
            if n == -1:
                reply = _reply(root, c)
                out[c.move] = f"{san} allows checkmate: {reply} ends the game." if reply else f"{san} allows mate in 1."
            else:
                out[c.move] = (
                    f"After {san} your opponent has a forced {_mates_in(-n)}: whatever you play, they mate "
                    "if they find the moves."
                )
            continue
        avoided = f"{san} avoids the forced mate that {threat_san} allows ({_mates_in(threat_n)}),"
        if reason := _draw(root, c):
            out[c.move] = f"{avoided} and the game ends in a draw: {reason}."
        elif n is not None:  # it even mates
            out[c.move] = f"{avoided} and it mates first: {_mates_in(n)}."
        else:
            out[c.move] = f"{avoided} {_AFTER_AVOIDING_THE_MATE[outlook(c, root)]}"
    return out


def _lost(root: chess.Board, moves: list[Choice], mates: dict[str, int | None]) -> dict[str, str]:
    longest = max(-(m or 0) for m in mates.values())
    best = next(c for c in moves if -(mates[c.move] or 0) == longest)
    best_san = _san(root, best)
    out: dict[str, str] = {}
    for c in moves:
        san, n = _san(root, c), -(mates[c.move] or 0)
        if n == longest:
            out[c.move] = (
                f"Every move here loses to a forced mate. {san} holds out the longest: {_mates_in(n)}, and your "
                "opponent still has to find every move."
            )
        else:
            out[c.move] = (
                f"After {san} you are mated in {n}. Every move loses to a forced mate, but {best_san} holds out "
                f"longer: {_mates_in(longest)}."
            )
    return out


def card_texts(root: chess.Board, card: CardSpec) -> dict[str, str] | None:
    """The `[%why]` text of each move of `card` by UCI, when the card is about a forced mate (an attack, a defence
    or a lost position; see the module); None otherwise. `root` is the position the moves are played from, with
    the game's moves before it when they are known (for the repetition rule)."""
    moves = [card.played, *card.alternatives]
    mates = {c.move: _mate(c, root) for c in moves}
    if any(m is not None and m > 0 for m in mates.values()):
        return _attack(root, moves, mates)
    if all(m is not None and m < 0 for m in mates.values()):
        return _lost(root, moves, mates) if len(moves) > 1 else None
    if mates[card.played.move] is not None:  # mated, and some other move is not
        return _defence(root, moves, mates, card.played)
    return None
