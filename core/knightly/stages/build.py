"""Stage 4, build: puzzles and their notes, from the candidates.

Input: the candidates (stage 3), most promising first. Each gets the full search, to `cfg.annotate.sf_depth` with
one line per legal move, and the full setup (`select.build_card`): if a played move is more than `min_loss` worse
than the best and not a good move, it is a puzzle: one note with two puzzles, the position before the mistake and
the position after it (the punishment), plus one note for each later position of its solution trees that the rules
of follow.py make a note (deepest first). A card is one move and the opponent's replies to it, for every move on
it (`follow.Tree.fill`). Output: the notes (`NoteSpec`, handed to `on_note` as soon as each is built) and
the puzzle records (`puzzles.Store`).

A puzzle very similar to one already made is not a note of its own: the old puzzle's note gets a comment for each
correct answer instead (`similar.py`). How often each move was played in a position (`stats.py`) goes in the
note's Notes field and is refreshed when the games change.

Notes built under older rules (`puzzles.RULES`) are rebuilt (`repair`): each is edited in place, keeping its
cards, and gets whatever the old rules left out. A card is never removed. (Repairing and refreshing the notes
already in the collection belong to the manage stage; they move there next.)
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

import chess
import chess.pgn

from .. import notes as notes_mod
from .. import similar, stats, statsview
from ..cache import fen_key
from ..config import Config
from ..explain import cached_best_pv, card_texts
from ..follow import ACCEPT, FORBID, Decision, Tree
from ..model import CardSpec, Choice, Game, NoteSpec
from ..progress import Tracker
from ..puzzles import RULES, Puzzle, Store, puzzle_id
from ..select import ACCEPTED, _choices, _graded, build_card, build_punish, grade_position
from ..thresholds import Thresholds
from .annotate import Annotator, Unit
from .budget import Budget, Stop
from .candidates import Ledger
from .report import Reporter


def _explain(root: chess.Board, card: CardSpec, pv_of) -> None:
    """Write each move's `[%why]` text on the card (see explain.card_texts)."""
    texts = card_texts(root, card, pv_of)
    for c in [card.played, *card.alternatives]:
        c.why = texts.get(c.move, "")


def _from_a_tree(p: Puzzle) -> bool:
    """A note of a position inside a tree starts from that position, not from the game's first move."""
    return '[FEN "' in p.pgn


def pick_mistake(
    choices: list[Choice], good: set[str], loss: dict[str, float], played: dict[str, int]
) -> Choice | None:
    """The mistake of a note inside a tree (its second card punishes it), among `choices` (best first) that are not in
    `good`: the one our games played most there (`played`: move -> games), else the best refused move (it loses
    `follow.ACCEPT` or more and less than `follow.FORBID`), else the best other one."""
    others = [c for c in choices if c.move not in good]
    if not others:
        return None
    seen = [c for c in others if played.get(c.move)]
    if seen:
        return max(seen, key=lambda c: played[c.move])
    refused = [c for c in others if ACCEPT <= loss[c.move] < FORBID]
    if refused:
        return refused[0]
    return next((c for c in others if loss[c.move] >= ACCEPT), others[0])


class Builder:
    def __init__(
        self,
        games: list[Game],
        analyser,
        cfg: Config,
        store: Store,
        ledger: Ledger,
        annotator: Annotator,
        budget: Budget,
        report: Reporter,
        tracker: Tracker,
        *,
        existing: dict[str, str] | None = None,
        make: bool = True,
        on_note: Callable[[NoteSpec], None] | None = None,
        thresholds: Thresholds | None = None,
    ):
        """`games` newest first. `existing`: note key → PGN of the collection's notes. `make=False`
        (pre-calculating): confirm candidates and warm the cache, make and change no notes. `thresholds`: how much
        a move must lose to be a puzzle (None: `select.min_loss`)."""
        self.games = games
        self.thresholds = thresholds
        self.an, self.cfg, self.store, self.ledger = analyser, cfg, store, ledger
        self.annotator, self.budget, self.report, self.tracker = annotator, budget, report, tracker
        self.existing = dict(existing or {})
        self.make = make
        self.on_note = on_note or (lambda spec: None)
        # Notes in the collection built under older rules, by note key, until they are rebuilt.
        self.stale = {
            p.key: p for p in ledger.known.values() if p.stored and p.rules < RULES and p.key in self.existing
        }
        self.by_fen = stats.collect_positions(games)  # for the Notes field: matched whatever the ply
        self.notes: list[NoteSpec] = []
        self.made: set[str] = set()  # keys of the notes made in this run
        self.found = 0  # mistakes confirmed (made, or only found when `make` is off)
        self.cards = 0  # cards made in this run (what `budget.want` limits)
        self.unconfirmed = False  # a repaired note was written that only the next run can see arrived

    def confirm(self, u: Unit, ply: int, tries: Iterable[tuple[str, float]]) -> None:
        """Full-strength look at the candidate's worst played moves; the first that is no good move makes the
        puzzle."""
        self.report.say(
            f"Ply {ply}: making a puzzle at full strength",
            f"depth {self.cfg.annotate.sf_depth}, every move",
            f"ply {ply}: a move losing {u.loss():.0f} %",
        )
        self.tracker.plan(1)
        for move, _loss in tries:
            st = u.played[move]
            game = (st.mine_game if u.mine else st.opp_game) or self.games[0]
            game_opponent = "" if u.mine else ((game.black if game.user_is_white else game.white) or "Your opponent")
            card = build_card(
                u.board.copy(stack=False),
                ply,
                move,
                self.an,
                self.cfg,
                game_opponent,
                thresholds=self.thresholds,
                phase=u.pos.phase,
            )
            self.tracker.advance()
            if card is None:
                continue
            self.found += 1
            self.report.found()
            if self.make:
                self._add(u, game, card)
            self.report.step = ""  # report the new count
            return

    def _stats_sections(self, p: Puzzle) -> list[str]:
        """The explorer tables of the note's two positions (each only when two games reached it)."""
        out = [statsview.section(1, self.by_fen.get(fen_key(p.fen)), nags=p.moves, mistake=p.played)]
        if p.after_fen:
            out.append(
                statsview.section(2, self.by_fen.get(fen_key(p.after_fen)), "After the mistake: ", nags=p.after_moves)
            )
        return out

    def _notes_of(self, p: Puzzle) -> str:
        return notes_mod.puzzle_notes(p.head, self._stats_sections(p), [c for cs in p.links.values() for c in cs])

    def _add(self, u: Unit, game: Game, card: CardSpec) -> None:
        """The notes of a mistake: one for every decision position of its two trees, deepest first, then the
        mistake's own. A position that is a card already is never made again. Stops between notes at the
        card limit (the mistake is found again next time and only the missing notes are made)."""
        similar_to = self._similar(u.board)
        if similar_to is not None:
            self._merge(similar_to, u, card.ply)
            return
        self.grow(u.board.fen(), game, card)

    def grow(self, fen: str, game: Game, card: CardSpec) -> None:
        """`_add` without the similarity check, for the mistake at `fen`."""
        ply = card.ply
        # The boards carry the game's moves up to the puzzle, for the repetition and fifty-move rules.
        hist = chess.Board()
        for m in game.moves[:ply]:
            hist.push_uci(m)
        after = hist.copy()
        played_san = hist.san(chess.Move.from_uci(card.played.move))
        after.push_uci(card.played.move)
        second = build_punish(after.copy(stack=False), ply + 1, played_san, self.an, self.cfg, mine=card.mine)
        tree = Tree(self.an, self.cfg, self.tracker, protected={fen_key(hist.fen()), fen_key(after.fen())})
        tree.grow(hist, card, solver=hist.turn)
        if second is not None:
            tree.grow(after, second, solver=after.turn, include_played=True)
        for d in sorted(tree.decisions, key=lambda d: -d.depth):  # the leaves first, then towards the root
            self.sub_note(d, game, tree)
            if self.cards >= self.budget.want:
                raise Stop()
        self._root_note(fen, game, card, second, hist, after, tree)

    def _cached_pv(self, board: chess.Board) -> tuple[str, ...]:
        """The best line of `board` from the cache only (no engine call), for the explanations. An analyser with no
        cache has no line to give."""
        cache = getattr(self.an, "cache", None)
        return cached_best_pv(cache, board, self.cfg.annotate.sf_depth) if cache is not None else ()

    def _root_note(
        self,
        fen: str,
        game: Game,
        card: CardSpec,
        second: CardSpec | None,
        hist: chess.Board,
        after: chess.Board,
        tree: Tree,
    ) -> None:
        ply = card.ply
        key = notes_mod.puzzle_key(card.fen_key, ply)
        self._release(key)
        if second is not None and fen_key(after.fen()) in self.ledger.claimed:
            second = None  # that position is a card already
        # A card is a move and the replies to it: what the trees hold below is the notes of their own.
        tree.fill(hist, card.alternatives)
        if second is not None:
            tree.fill(after, [second.played, *second.alternatives])
        else:
            tree.fill(hist, [card.played])
        # The explanations (see explain.py): each accepted line goes on along the cached best line below its replies.
        _explain(chess.Board(fen), card, self._cached_pv)
        if second is not None:
            _explain(after.copy(stack=False), second, self._cached_pv)
        p = Puzzle(
            key=key,
            fen=fen,
            ply=ply,
            moves={card.played.move: card.played.nag, **{c.move: c.nag for c in card.alternatives}},
            played=card.played.move,
            after_fen=after.fen() if second else "",
            after_ply=ply + 1 if second else 0,
            head=notes_mod.puzzle_head(game, card),
            after_moves=self._moves_of(second),
        )
        self._write_notes_field(p)
        spec = notes_mod.build_puzzle(
            game,
            self.annotator.scores_of(game),
            card,
            second,
            p.notes,
            self.cfg.annotate.inaccuracy,
            self.annotator.nags(game, {ply}),
        )
        self._emit(p, spec)

    @staticmethod
    def _moves_of(card: CardSpec | None) -> dict[str, int]:
        return {} if card is None else {card.played.move: card.played.nag, **{c.move: c.nag for c in card.alternatives}}

    def _write_notes_field(self, p: Puzzle) -> None:
        if p.key in self.stale:  # the comments from similar positions stay
            p.links = dict(self.stale[p.key].links)
        p.notes = self._notes_of(p)

    def _release(self, key: str) -> None:
        """The positions of a note being rebuilt are free for it again."""
        if key in self.stale:
            self.ledger.claimed.difference_update(self.stale[key].card_ids)

    def _emit(self, p: Puzzle, spec: NoteSpec) -> None:
        p.tags, p.pgn, p.cards, p.card_ids = spec.tags, spec.pgn, spec.cards, spec.card_ids
        p.rules = RULES
        old = self.stale.pop(p.key, None)
        if old is not None:
            have = notes_mod.card_ids(self.existing[p.key])  # the cards the note in the collection has
            self.ledger.claimed.update(have)
            if set(have) - set(spec.card_ids):  # it would lose a card: the note stays as it is, to be tried again
                return
            spec.new_cards = len(set(spec.card_ids) - set(have))
            if spec.pgn != self.existing[p.key]:
                # Written below, but only the next run sees whether it reached the collection: until then
                # the record stays on the old rules.
                p.rules = old.rules
                self.unconfirmed = True
        self.store.put(p)
        self.ledger.known[p.id] = p
        self.ledger.claimed.update(spec.card_ids)
        if old is not None:
            if spec.pgn == self.existing[p.key]:
                return  # the note is as the current rules make it
            self.existing[p.key] = spec.pgn
        self.made.add(p.key)
        self.cards += spec.new_cards
        self._out(spec)
        self.tracker.found(self.cards, self.budget.want if self.budget.capped else 0)

    def sub_note(self, d: Decision, game: Game, tree: Tree) -> None:
        """The note of a decision position X: find an accepted move there (with the opponent's replies), and punish
        the mistake (`pick_mistake`; the position after it). Not made when X is a card already; the second card is
        left out when its position is a card already or the game is decided there."""
        key = fen_key(d.fen)
        pkey = notes_mod.puzzle_key(key, d.ply)
        old = self.stale.get(pkey)
        rebuild = old is not None and _from_a_tree(old)
        if key in self.ledger.claimed and not rebuild:
            return
        here = chess.Board(d.fen)
        _, by_move = grade_position(here, self.an, self.cfg)
        if not by_move:
            return
        good = set(d.good)
        graded = _graded(here, by_move, self.cfg, self.an, good)  # the accepted moves are the tree's
        losses = {g.move: g.loss for g in graded}
        _, choices = _choices(graded, by_move, self.cfg)  # best first
        seen = self.by_fen.get(key)
        mistake = pick_mistake(choices, good, losses, {m: s.games for m, s in seen.moves.items()} if seen else {})
        if rebuild:  # the note keeps asking about its own mistake, whatever the games played since
            mistake = next((c for c in choices if c.move == old.played and c.move not in good), mistake)
        if mistake is None:
            return
        board = here
        user = chess.WHITE if game.user_is_white else chess.BLACK
        mine = board.turn == user
        best = choices[0]
        loss = losses[mistake.move]
        best_san = board.san(chess.Move.from_uci(best.move))
        mistake_san = board.san(chess.Move.from_uci(mistake.move))
        comment = (
            f"{mistake_san} loses {loss:.0f}% win rate. {best_san} was best."
            if mine
            else f"{mistake_san} loses {loss:.0f}% win rate for your opponent here. {best_san} was best."
        )
        others = tree.fill(here, [c for c in choices if c is not mistake])
        first = CardSpec(
            fen_key=key,
            ply=d.ply,
            played=mistake,
            alternatives=others,
            loss=loss,
            comment=comment,
            mine=mine,
        )
        self._release(pkey)
        after = board.copy(stack=False)
        after.push_uci(mistake.move)
        second = None
        if fen_key(after.fen()) not in self.ledger.claimed:
            second = build_punish(after.copy(stack=False), d.ply + 1, mistake_san, self.an, self.cfg, mine=mine)
        if second is not None:
            tree.fill(after, [second.played, *second.alternatives])
        else:
            tree.fill(here, [mistake])
        p = Puzzle(
            key=pkey,
            fen=d.fen,
            ply=d.ply,
            moves={mistake.move: mistake.nag, **{c.move: c.nag for c in others}},
            played=mistake.move,
            after_fen=after.fen() if second else "",
            after_ply=d.ply + 1 if second else 0,
            head=notes_mod.puzzle_head(game, first),
            after_moves=self._moves_of(second),
        )
        self._write_notes_field(p)
        spec = notes_mod.build_puzzle(
            game, [], first, second, p.notes, self.cfg.annotate.inaccuracy, lead=(d.before_fen, d.reply)
        )
        self._emit(p, spec)

    def _similar(self, board: chess.Board) -> Puzzle | None:
        best: tuple[int, Puzzle] | None = None
        for p in self.ledger.known.values():
            if not p.stored:
                continue
            other = chess.Board(p.fen)
            if similar.is_similar(other, board):
                n = len(similar.diff(other, board))
                if best is None or n < best[0]:
                    best = (n, p)
        return best[1] if best else None

    def _merge(self, p: Puzzle, u: Unit, ply: int) -> None:
        """Instead of a new note: `p`'s note gets a comment for each of its correct answers (and the mistake)."""
        old = chess.Board(p.fen)
        graded, _ = grade_position(u.board, self.an, self.cfg)
        nag_here = {g.move: g.nag for g in graded}
        why = similar.describe(old, u.board)
        out = []
        for m in dict.fromkeys([*p.good(), p.played]):
            if m not in nag_here:  # not a legal move here: nothing to say
                continue
            out.append(
                similar.comment(
                    old.san(chess.Move.from_uci(m)), p.moves.get(m) in ACCEPTED, nag_here[m] in ACCEPTED, why
                )
            )
        bid = puzzle_id(u.pos.fen, ply)
        p.links[bid] = out
        self.ledger.merged.add(bid)
        self.store.put(p)
        self.refresh(p)

    def _out(self, spec: NoteSpec) -> None:
        """Hand a note on. A note in the collection keeps its generated tags when the settings say so."""
        if spec.key in self.existing and not self.cfg.manage.update_tags:
            spec.retag = False
        self.notes.append(spec)
        self.on_note(spec)

    # --- a note's Notes field (the manage stage refreshes every note's; a merge refreshes the old note's)
    def refresh(self, p: Puzzle) -> None:
        """Write `p`'s note again when its Notes field would now read differently (new games, new comments)."""
        if not self.make or (p.key not in self.existing and p.key not in self.made):
            return
        text = self._notes_of(p)
        if text == p.notes:
            return
        p.notes = text
        self.store.put(p)
        pgn = self.existing.get(p.key) or p.pgn
        ids = notes_mod.card_ids(pgn) or p.card_ids  # of the PGN written: the record may be ahead of the note
        spec = NoteSpec(
            key=p.key,
            pgn=pgn,
            cards=notes_mod.clozes(ids.values()),
            notes=text,
            tags=p.tags,
            card_ids=ids,
            new_cards=0,
        )
        self._out(spec)
