"""The `[%why]` text of every move of a card (issues #38, #78 and #96): only what is certain on the engine's lines.

A line is the move and its principal variation from the card's root search (`Choice.pv`, cached with the search: no
engine call here). Each move is told by one fact (`why.py`), or gets no text:

- what the move itself wins or loses once the captures after it are over (`material.exchange`), or the forced mate
  of its line; a tactical move (`pillars.is_tactical`: the material moves by at least a minor piece against the
  static count) is told as a tactic. A loss is told only when the engine's answer takes;
- else, for a move that is not the best one, the opponent's answer in its line, when that answer wins material
  or attacks a piece (not a pawn) that cannot stay (a check is told only along with one of these);
- for the best move when its own captures win nothing: what its line wins within four moves each, counted where the
  line is quiet and nothing hangs ("f5+ wins a knight"); else, when that line gives up no piece, a plain positional
  fact (castles, develops, a rook on an open file, a knight in the center, a passed pawn pushed);
- the best move adds its motif (`card.motifs`, from the tagger: a mistake's card only), when a reader sees it on
  the board.

Comparing where two lines end (material, then mobility, space, weak pawns: #78's counts) was dropped in #96: lines of
different moves trade different pieces, and the pieces such a sentence named were often not the ones won. Everything
is seen from the side to move at the card's root, which is the side the user plays.

A card about a forced mate (some move mates, the move played is mated, or every move is) is told apart, in plain
words about the mate (`mates.py`).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import chess

from . import mates
from .material import VALUES, evaluate, exchange, material
from .model import CardSpec, Choice, NoWdl
from .pillars import PIECES, is_tactical
from .why import (
    MOTIFS,
    captures_text,
    fork_text,
    gain_text,
    misses_text,
    motif_text,
    positional_text,
    recapture_text,
    reply_text,
    state_text,
    tactic_text,
)

__all__ = ["card_texts"]


def _line(c: Choice) -> list[str]:
    """The moves of `c`'s line: the move, then the rest of its principal variation."""
    return list(c.pv) if c.pv and c.pv[0] == c.move else [c.move]


def _mate(c: Choice, me: chess.Color) -> int | None:
    """The forced mate of `c`'s line from `me`'s side (positive: `me` mates)."""
    if c.score.mate is None:
        return None
    return c.score.mate if me == chess.WHITE else -c.score.mate


def _balance(board: chess.Board, me: chess.Color) -> dict[int, int]:
    return {pt: len(board.pieces(pt, me)) - len(board.pieces(pt, not me)) for pt in PIECES}


@dataclass(frozen=True)
class _Gain:
    """What a move itself does to the material once the captures after it are over (from the root mover's side)."""

    won: dict[int, int]
    lost: dict[int, int]
    net: int  # in pawns (material.VALUES), of what is told
    whole: int  # in pawns, all the exchange search finds: what moves are compared by
    tactical: bool  # pillars.is_tactical: the count moves by a minor piece against the static one
    exchanges: bool  # captures follow the move before the count
    answer_takes: bool  # the engine's answer in the move's line is a capture
    check_only: bool  # a check that takes nothing: the count after it (the opponent must answer the check) is unsure
    answer_was_there: bool  # the answer's capture was there before the move: the move did not let it happen


def _gain(root: chess.Board, c: Choice, me: chess.Color) -> _Gain:
    after = root.copy(stack=False)
    after.push_uci(c.move)
    after_move = after.copy(stack=False)
    static = -material(after, after.turn)
    settled = -evaluate(after)
    line = _line(c)
    answer = chess.Move.from_uci(line[1]) if len(line) > 1 else None
    answer_takes = answer is not None and answer in after.legal_moves and after.is_capture(answer)
    answer_checks = answer is not None and answer in after.legal_moves and after.gives_check(answer)
    trades = exchange(after)
    for m in trades:
        after.push(m)
    before, now = _balance(root, me), _balance(after, me)
    now_raw = dict(now)
    # a promotion is a pawn that became a piece, not a piece won: counted as the pawn it was
    moves = [chess.Move.from_uci(c.move), *trades]
    mover = root.turn
    for i, m in enumerate(moves):
        if m.promotion:
            square = m.to_square  # followed through the captures after it: taken, it was only a pawn lost
            for later in moves[i + 1 :]:
                if later.to_square == square:
                    square = None
                    break
                if later.from_square == square:
                    square = later.to_square
            if square is not None:
                sign = 1 if (mover if i % 2 == 0 else not mover) == me else -1
                now[m.promotion] -= sign
                now[chess.PAWN] += sign
    diff = {pt: now[pt] - before[pt] for pt in PIECES}
    # for comparing moves, a promotion counts at its full worth: letting the opponent queen is a loss
    whole = sum(VALUES[pt] * (now_raw[pt] - before[pt]) for pt in PIECES)
    # a knight for a bishop is an even trade: not named as a piece won and one lost
    even = min(abs(diff[chess.KNIGHT]), abs(diff[chess.BISHOP])) if diff[chess.KNIGHT] * diff[chess.BISHOP] < 0 else 0
    for pt in (chess.KNIGHT, chess.BISHOP):
        diff[pt] -= even if diff[pt] > 0 else -even
    won = {pt: d for pt, d in diff.items() if d > 0}
    lost = {pt: -d for pt, d in diff.items() if d < 0}
    tactical = is_tactical(False, static, settled)
    if not tactical:
        # a plain move wins only what it takes itself (the exchange may also count captures the position offered
        # whatever was played), unless it can still be taken back: the exchange does, or the answer checks first
        # and may take back a move later
        move = chess.Move.from_uci(c.move)
        own = _taken(root, move)
        back = answer_checks or any(m.to_square == move.to_square for m in trades)
        won = {own: 1} if own is not None and not back else {}
        if back or not (answer_takes and trades and trades[0] == answer):  # won and lost told together, or neither
            lost = {}  # what the exchange says it loses is not what the engine's answer takes
    net = sum(VALUES[pt] * (won.get(pt, 0) - lost.get(pt, 0)) for pt in PIECES)
    check_only = after_move.is_check() and not root.is_capture(chess.Move.from_uci(c.move))
    was_there = False
    if answer_takes and not root.is_check():
        passed = root.copy(stack=False)
        passed.push(chess.Move.null())
        was_there = (
            answer in passed.legal_moves
            and passed.is_capture(answer)
            and passed.piece_type_at(answer.to_square) == after_move.piece_type_at(answer.to_square)
            # and it won something then too: the piece hung
            and _hanging(passed, answer.to_square, passed.piece_type_at(answer.from_square))
        )
    exchanges = bool(trades) and (answer_takes or tactical)
    return _Gain(won, lost, net, whole, tactical, exchanges, answer_takes, check_only, was_there)


def _taken(board: chess.Board, move: chess.Move) -> int | None:
    """The piece type `move` takes on `board`, or None."""
    if board.is_en_passant(move):
        return chess.PAWN
    return board.piece_type_at(move.to_square) if board.is_capture(move) else None


def _recapture(root: chess.Board, c: Choice) -> bool:
    """`c` takes the piece that has just taken on its square (the opponent's last move was a capture there)."""
    if not root.move_stack or root.peek().to_square != chess.Move.from_uci(c.move).to_square:
        return False
    before = root.copy()
    last = before.pop()
    return before.is_capture(last)


def _gain_text(root: chess.Board, c: Choice, g: _Gain) -> str:
    san = _san(root, c)
    if g.tactical:
        return tactic_text(san, g.won, g.lost)
    if _recapture(root, c) and not g.lost and sum(g.won.values()) == 1:
        return recapture_text(san, chess.square_name(chess.Move.from_uci(c.move).to_square))
    return gain_text(san, g.won, g.lost, exchanges=g.exchanges)


def _value(board: chess.Board, move: chess.Move) -> int:
    """The side to move's material after `move`, once the captures are over (`material.move_values` for one move)."""
    after = board.copy(stack=False)
    after.push(move)
    return -evaluate(after)


def _quiet(board: chess.Board) -> int:
    """What the side to move keeps by a move that takes nothing: passing, once the opponent's captures are over (all
    its moves are searched when it is in check)."""
    if board.is_check():
        return max((_value(board, m) for m in board.legal_moves if not board.is_capture(m)), default=-100)
    passed = board.copy(stack=False)
    passed.push(chess.Move.null())
    return -evaluate(passed)


def _takes_back(board: chess.Board, square: chess.Square) -> int:
    """What the side to move gains by taking on `square` (once the captures are over), against its best other move:
    captures elsewhere count on both sides, so a free pawn on the other wing is not taken for winning back."""
    captures = [m for m in board.legal_moves if board.is_capture(m)]
    on = [_value(board, m) for m in captures if m.to_square == square]
    if not on:
        return -100
    rest = [_value(board, m) for m in captures if m.to_square != square]
    if any(not board.is_capture(m) for m in board.legal_moves):
        rest.append(_quiet(board))
    return max(on) - (max(rest) if rest else material(board, board.turn))


def _can_take(board: chess.Board, frm: chess.Square, to: chess.Square) -> bool:
    """The piece on `frm` (not the side to move's) could legally take on `to`, were it its move: not pinned."""
    other = board.copy(stack=False)
    other.turn = not board.turn
    return any(m.from_square == frm and m.to_square == to for m in other.legal_moves)


def _safe(board: chess.Board, square: chess.Square) -> bool:
    """The piece on `square` can stay: no enemy piece attacks it, or it is defended and no cheaper piece attacks it."""
    piece = board.piece_at(square)
    assert piece is not None
    attackers = [board.piece_type_at(a) for a in board.attackers(not piece.color, square)]
    return not attackers or not _hanging(board, square, min(attackers, key=lambda pt: VALUES.get(pt, 100)))


def _hanging(board: chess.Board, square: chess.Square, attacker: int) -> bool:
    """The piece on `square` cannot stay: nothing of its own defends it, or a cheaper piece attacks it."""
    piece = board.piece_at(square)
    assert piece is not None
    defended = board.is_attacked_by(piece.color, square)
    return not defended or VALUES[piece.piece_type] > VALUES.get(attacker, 100)  # a king takes only what is free


def _reply(root: chess.Board, c: Choice) -> tuple[str, bool]:
    """The opponent's answer in `c`'s line, when it wins material (what it takes is not won back by the captures
    after it) or attacks a piece (not a pawn) that cannot stay; a check is told only along with one of these. The
    flag: the answer takes."""
    line = _line(c)
    if len(line) < 2:
        return "", False
    b = root.copy(stack=False)
    b.push(chess.Move.from_uci(line[0]))
    reply = chess.Move.from_uci(line[1])
    if reply not in b.legal_moves:
        return "", False
    reply_san = b.san(reply)
    taken = (
        (chess.PAWN if b.is_en_passant(reply) else b.piece_type_at(reply.to_square)) if b.is_capture(reply) else None
    )
    first = chess.Move.from_uci(line[0])
    own = _taken(root, first)
    if taken is not None and own is not None and reply.to_square == first.to_square and VALUES[own] >= VALUES[taken]:
        taken = None  # it takes back the piece that took: a trade, or the move came out ahead
    # the piece that moved to attack: for castling, the rook
    square = reply.to_square
    if b.is_castling(reply):
        square = chess.square(5 if b.is_kingside_castling(reply) else 3, chess.square_rank(reply.to_square))
    me = not b.turn
    before = material(b, me)
    # our captures that were there whatever the answer (we could make them were it our move): what they win is
    # not winning back what the answer takes
    offered: set[str] = set()
    if not b.is_check():
        b.push(chess.Move.null())
        offered = {m.uci() for m in b.legal_moves if b.is_capture(m)}
        b.pop()
    b.push(reply)
    static = material(b, me)
    free = max(
        [_value(b, m) - static for m in b.legal_moves if m.uci() in offered and m.to_square != reply.to_square],
        default=0,
    )
    back = _takes_back(b, square)  # what taking the answering piece is worth, against any other move
    if taken is not None and (back >= VALUES[taken] or before - evaluate(b) + max(free, 0) < VALUES[taken]):
        taken = None  # won back (on its square or elsewhere), or a trade: not the reason
    attacker = b.piece_type_at(square)
    me = b.turn
    if back > 0:
        attacker = None  # the answering piece can be taken with gain: no threat to tell
    targets = [
        sq
        for sq in b.attacks(square) & b.occupied_co[me] & ~b.kings & ~b.pawns
        if attacker is not None and _can_take(b, square, sq) and _hanging(b, sq, attacker)
    ]
    attacked = None
    if targets:
        sq = max(targets, key=lambda t: VALUES[b.piece_type_at(t)])
        attacked = (b.piece_type_at(sq), chess.square_name(sq))
    if taken is None and attacked is None:  # a check alone is not why the move is worse
        return "", False
    return reply_text(_san(root, c), reply_san, taken=taken, check=b.is_check(), attacked=attacked), taken is not None


def _captures(root: chess.Board, c: Choice) -> list[tuple[str, bool, int]] | None:
    """The captures right after `c` (a move that takes nothing) in its line, the answer's first, while each move
    takes, when there are two or more and they leave the mover short: (move, by the opponent, piece type taken). None otherwise."""
    b = root.copy(stack=False)
    line = _line(c)
    if root.is_capture(chess.Move.from_uci(line[0])):
        return None  # a capture is told by its count ("loses a rook for a knight")
    b.push_uci(line[0])
    steps: list[tuple[str, bool, int]] = []
    net = 0
    for u in line[1:]:
        m = chess.Move.from_uci(u)
        if m not in b.legal_moves or not b.is_capture(m):
            break
        pt = _taken(b, m)
        assert pt is not None
        theirs = b.turn != root.turn
        steps.append((b.san(m), theirs, pt))
        net += -VALUES[pt] if theirs else VALUES[pt]
        b.push(m)
    if len(steps) < 2 or net >= 0:
        return None
    return steps


def _fork(root: chess.Board, c: Choice) -> list[tuple[int, str]]:
    """The pieces the moved piece attacks at once after `c`, when two or more: the king (in check), and pieces
    (not pawns) that cannot stay (`_hanging`). Most valuable first."""
    b = root.copy(stack=False)
    move = chess.Move.from_uci(c.move)
    if root.is_castling(move):
        return []
    b.push(move)
    sq = move.to_square
    attacker = b.piece_type_at(sq)
    if not _safe(b, sq):
        return []  # the opponent takes the forking piece
    targets = []
    for t in b.attacks(sq) & b.occupied_co[b.turn]:
        pt = b.piece_type_at(t)
        if pt == chess.KING or (pt != chess.PAWN and _can_take(b, sq, t) and _hanging(b, t, attacker)):
            targets.append((pt, chess.square_name(t)))
    targets.sort(key=lambda x: (x[0] != chess.KING, -VALUES.get(x[0], 0)))
    return targets if len(targets) >= 2 else []


def _standing(score, white: bool) -> tuple[int, str]:
    """How the game stands for the mover (`white`'s side) by the engine's WDL: a rank and its name."""
    pct = score.win_pct(white)
    w, d, l = score.wdl
    if pct >= 85:
        return 4, "winning"
    if pct >= 65:
        return 3, "better"
    if pct > 35:
        return 2, "draw" if d * 2 >= w + d + l else "level"
    if pct > 15:
        return 1, "worse"
    return 0, "losing"


_CENTER = chess.SquareSet([chess.D4, chess.E4, chess.D5, chess.E5])
_HOMES = {
    chess.WHITE: {chess.B1: chess.KNIGHT, chess.G1: chess.KNIGHT, chess.C1: chess.BISHOP, chess.F1: chess.BISHOP},
    chess.BLACK: {chess.B8: chess.KNIGHT, chess.G8: chess.KNIGHT, chess.C8: chess.BISHOP, chess.F8: chess.BISHOP},
}


def _positional(root: chess.Board, c: Choice) -> str:
    """One plain fact of what a quiet move does with its piece, checkable on the board: castling, a minor piece
    leaving its first square in the opening, a rook on an open or half-open file, a knight in the center, a passed
    pawn pushed. "" when it is none of these."""
    move = chess.Move.from_uci(c.move)
    if root.is_capture(move):
        return ""
    san, me = _san(root, c), root.turn
    pt = root.piece_type_at(move.from_square)
    after = root.copy(stack=False)
    after.push(move)
    if root.is_castling(move):
        return positional_text(san, "castle")
    if root.fullmove_number <= 15 and _HOMES[me].get(move.from_square) == pt:
        return positional_text(san, "develop", pt)
    if pt == chess.ROOK and chess.square_file(move.from_square) != chess.square_file(move.to_square):
        file = chess.square_file(move.to_square)
        mine = after.pieces(chess.PAWN, me) & chess.BB_FILES[file]
        theirs = after.pieces(chess.PAWN, not me) & chess.BB_FILES[file]
        if not mine:
            return positional_text(san, "open" if not theirs else "half-open", file=chess.FILE_NAMES[file])
    safe = _safe(after, move.to_square)
    if pt == chess.KNIGHT and move.to_square in _CENTER and move.from_square not in _CENTER and safe:
        return positional_text(san, "center", pt)
    if move.promotion:
        return positional_text(san, "promote", move.promotion)
    if pt == chess.PAWN and _passed(after, move.to_square, me):
        return positional_text(san, "passed", square=chess.square_name(move.to_square))
    return ""


def _passed(board: chess.Board, square: chess.Square, color: chess.Color) -> bool:
    """The pawn on `square` has no enemy pawn ahead of it on its file or the files beside it."""
    file, rank = chess.square_file(square), chess.square_rank(square)
    ahead = range(rank + 1, 8) if color == chess.WHITE else range(rank)
    for f in (file - 1, file, file + 1):
        if 0 <= f < 8 and any(board.piece_at(chess.square(f, r)) == chess.Piece(chess.PAWN, not color) for r in ahead):
            return False
    return True


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def _san(root: chess.Board, c: Choice) -> str:
    return root.san(chess.Move.from_uci(c.move))


def card_texts(root: chess.Board, card: CardSpec) -> dict[str, str]:
    """The `[%why]` text of each move of `card` (its played move and its alternatives), by UCI: the fact `facts`
    tells, or else what the move does to the win rate and the engine's line (always true, if it says little of why;
    the user may replace it). `root` is the position the card's moves are played from."""
    try:
        told = facts(root, card)
    except NoWdl:  # no win rates to compare moves by: only the lines
        told = {}
    moves = [card.played, *card.alternatives]
    white = root.turn == chess.WHITE
    try:
        best = max(moves, key=lambda c: c.score.win_pct(white))
        top = best.score.win_pct(white)
    except NoWdl:
        best, top = None, None
    said = "win rate" in (card.comment or "")  # the card's comment gives the played move's rate already
    out = {
        c.move: told.get(c.move) or _plain(root, c, None if said and c is card.played else top, white) for c in moves
    }
    played = card.played.move
    if best is not None and not told.get(played) and out[played]:
        out[played] = _join(out[played], _state(card, best, white))  # facts() adds it to a fact itself
    return out


def _plain(root: chess.Board, c: Choice, top: float | None, white: bool) -> str:
    """What a move does to the win rate, and the first moves of its line."""
    b = root.copy(stack=False)
    sans = []
    for u in _line(c)[:4]:
        m = chess.Move.from_uci(u)
        if m not in b.legal_moves:
            break
        sans.append(b.san(m))
        b.push(m)
    if not sans:
        return ""
    line = f"The engine's line: {' '.join(sans)}."
    if top is None:
        return line
    pct = c.score.win_pct(white)
    loss = top - pct
    n = f"{pct:.0f}"
    an = "an" if n.startswith("8") or n in ("11", "18") else "a"  # eighty, eleven, eighteen
    rate = f"{sans[0]} loses {loss:.0f}% win rate." if round(loss) >= 1 else f"{sans[0]} keeps {an} {n}% win rate."
    return f"{rate} {line}"


def facts(root: chess.Board, card: CardSpec) -> dict[str, str]:
    """The fact each move of `card` gets, by UCI, or "" when there is none certain to tell (see the module's
    docstring)."""
    me = root.turn
    moves = [card.played, *card.alternatives]
    if (mate := mates.card_texts(root, card)) is not None:
        return mate
    if len(moves) < 2:
        return {c.move: "" for c in moves}
    white = me == chess.WHITE
    best = max(moves, key=lambda c: c.score.win_pct(white))  # the first of equals: the played move, then best first
    motif = next((motif_text(m) for m in card.motifs if m in MOTIFS), "")
    gains = {c.move: _gain(root, c, me) for c in moves}
    top = gains[best.move]
    out: dict[str, str] = {}
    losses: set[str] = set()  # the moves told by what they lose
    best_gain = ""
    best_net = 0
    for c in moves:
        g, mate = gains[c.move], _mate(c, me)
        if mate is not None:
            text = tactic_text(_san(root, c), {}, {}, mate)
        elif c is not best and c.score.win_pct(white) >= best.score.win_pct(white):
            text = ""  # as good as the best: no reason to tell
        elif c is best:  # a loss no move avoids is not why it is best
            if g.answer_was_there and g.lost:  # a capture the position offered whatever was played: not this move's
                g = replace(g, lost={}, exchanges=False, net=sum(VALUES[pt] * n for pt, n in g.won.items()))
            told = g.net > 0 and g.whole > 0 and not (g.check_only and not g.tactical)
            if told and _recapture(root, c) and _same_recapture(root, c, card.played):
                told = False  # the played move takes back there too: recapturing is not why this one is best
            text = _gain_text(root, c, g) if told else ""
            recaptures = text.endswith(f"recaptures on {c.move[2:4]}.")
            if text and (fork := _fork(root, c)):
                text = f"{text[:-1]}: {fork_text(fork)}."
            if not recaptures:  # a recapture is not a gain to miss
                best_gain, best_net = text, g.net
            if not text and g.whole >= 0:
                count = _line_count(root, c)
                worth = _worth(*count) if count is not None else 0
                if count is not None and worth >= 1:
                    text = tactic_text(_san(root, c), *count)  # what its line wins a few moves on
                    best_gain, best_net = text, worth
                elif worth >= -1:  # its line gives up no piece (else the move is about the material)
                    text = _positional(root, c)  # no material to tell: what the move does to its piece
        elif g.lost and g.whole < top.whole and (steps := _captures(root, c)):
            text = captures_text(_san(root, c), steps)  # the captures of its line, one by one
            losses.add(c.move)
        elif (
            g.lost
            and g.whole < top.whole
            and not root.is_capture(chess.Move.from_uci(c.move))
            and (answer := _reply(root, c))[1]
            and _line(c)[1:2] != _line(best)[1:2]
        ):
            text = answer[0]  # a quiet move whose answer takes: the answer says it
            losses.add(c.move)
        elif g.tactical and g.lost and g.whole < top.whole and (told := _gain_text(root, c, g)):
            text = told  # a tactic that loses (one that only wins less than the best is not told as a reason)
            losses.add(c.move)
        else:
            reply, takes = _reply(root, c)
            worse = g.whole < top.whole  # it loses more than the best move does
            if worse and g.lost and not takes and not g.check_only:
                # the answer captures, but what it takes alone is no gain (a trade): the exchange's count says it
                text = _gain_text(root, c, g)
                losses.add(c.move)
            elif takes and (not worse or _line(c)[1:2] == _line(best)[1:2]):
                text = ""  # the best move loses the same, or meets the same answer: not why this one is worse
            elif not takes and not worse and not _chased(root, c):
                text = ""  # an attack the piece answers by a trade, or by a piece's attack: not the reason
            else:
                text = reply
                if takes:
                    losses.add(c.move)
        forks = c is best and ": it forks " in text
        if c is best and text:  # a motif alone is no reason: the move then gets its win rate and line
            text = _join(text, "" if forks and motif == motif_text("fork") else motif)
        out[c.move] = text
    played = card.played
    if played is not best and _mate(played, me) is None:
        count = _line_count(root, played) if best_gain else None
        wins = max(gains[played.move].net, _worth(*count) if count is not None else 0)
        if best_gain and played.move not in losses and wins < best_net:  # it wins less
            out[played.move] = misses_text(_san(root, played), _san(root, best), best_gain)  # what it should have taken
        if out[played.move]:
            out[played.move] = _join(out[played.move], _state(card, best, white))
    return out


_LINE_PLIES = 8  # how far a line's material is followed: four moves each, what a player can still see
_LINE_MAX = 12  # the captures and checks it ends on are followed this far at most


def _worth(won: dict[int, int], lost: dict[int, int]) -> int:
    return sum(VALUES[pt] * n for pt, n in won.items()) - sum(VALUES[pt] * n for pt, n in lost.items())


def _line_count(root: chess.Board, c: Choice) -> tuple[dict[int, int], dict[int, int]] | None:
    """The pieces `c`'s line wins and gives up, counted where the line is quiet after its first `_LINE_PLIES` moves
    (no side in check, and its next move takes nothing, or the line ends), by `_LINE_MAX` moves. None when the root has captures pending
    (what the line wins may be only that), a promotion comes on the way, the line is shorter, or the count where it
    stops is not settled (either side can still take something there)."""
    me = root.turn
    if root.is_check() or evaluate(root) != material(root, me):
        return None
    b = root.copy(stack=False)
    line = [chess.Move.from_uci(u) for u in _line(c)]
    for i, m in enumerate(line[:_LINE_MAX]):
        if m not in b.legal_moves or m.promotion:
            return None
        b.push(m)
        nxt = line[i + 1] if i + 1 < len(line) else None
        if i + 1 >= _LINE_PLIES and not b.is_check() and (nxt is None or not b.is_capture(nxt)):
            break
    else:
        return None  # too short a line to count on, or not quiet by `_LINE_MAX`
    if not _settled(b):
        return None
    before, now = _balance(root, me), _balance(b, me)
    diff = {pt: now[pt] - before[pt] for pt in PIECES}
    even = min(abs(diff[chess.KNIGHT]), abs(diff[chess.BISHOP])) if diff[chess.KNIGHT] * diff[chess.BISHOP] < 0 else 0
    for pt in (chess.KNIGHT, chess.BISHOP):
        diff[pt] -= even if diff[pt] > 0 else -even
    won = {pt: d for pt, d in diff.items() if d > 0}
    lost = {pt: -d for pt, d in diff.items() if d < 0}
    return won, lost


def _settled(board: chess.Board) -> bool:
    """Nothing can be taken with gain on `board`, by either side: no check, and the count stands whoever moves."""
    if board.is_check() or evaluate(board) != material(board, board.turn):
        return False
    passed = board.copy(stack=False)
    passed.push(chess.Move.null())
    return evaluate(passed) == material(passed, passed.turn)


def _state(card: CardSpec, best: Choice, white: bool) -> str:
    """How the played move changed the game, when it changed its kind (a draw lost, a win thrown away)."""
    played = card.played
    if played is best:
        return ""
    try:
        (was, was_name), (now, now_name) = _standing(best.score, white), _standing(played.score, white)
    except NoWdl:
        return ""
    return state_text(was_name, now_name) if was - now >= 2 else ""


def _chased(root: chess.Board, c: Choice) -> bool:
    """The answer in `c`'s line is a pawn attacking a piece, which then moves away without taking (a tempo
    lost to the pawn)."""
    line = _line(c)
    if len(line) < 3:
        return False
    b = root.copy(stack=False)
    b.push_uci(line[0])
    reply = chess.Move.from_uci(line[1])
    if reply not in b.legal_moves or b.piece_type_at(reply.from_square) != chess.PAWN or b.is_capture(reply):
        return False
    b.push(reply)
    away = chess.Move.from_uci(line[2])
    chased = b.attacks(reply.to_square) & b.occupied_co[b.turn] & ~b.pawns & ~b.kings
    return away in b.legal_moves and away.from_square in chased and not b.is_capture(away)


def _same_recapture(root: chess.Board, c: Choice, other: Choice) -> bool:
    """`other` is another move that takes back on `c`'s square."""
    return other is not c and other.move[2:4] == c.move[2:4] and _recapture(root, other)
