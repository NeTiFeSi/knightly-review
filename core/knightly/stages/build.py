"""Stage 4, build: puzzles and their notes, from the candidates.

Input: the candidates (stage 3), game by game, newest first, biggest loss first in a game, up to the game's quotas
(`select.max_puzzles_per_game` and per phase, applied by the supervisor's `run_build`). Each gets the full search, to `cfg.annotate.sf_depth` with
one line per legal move, and the full setup (`select.build_card`): if a played move is more than `min_loss` worse
than the best and not a good move, it is a puzzle: one note with two puzzles, the position before the mistake and
the position after it (the punishment), plus one note for each later position of its solution tree where the
choice matters (deepest first). Output: the notes (`NoteSpec`, handed to `on_note` as soon as each is built) and
the puzzle records (`puzzles.Store`).

A puzzle very similar to one already made is not a note of its own: the old puzzle's note gets a comment for each
correct answer instead (`similar.py`). How often each move was played in a position (`stats.py`) goes in the
note's Notes field and is refreshed when the games change.

Notes built under older rules (`puzzles.RULES`) are rebuilt (`repair`): each is edited in place, keeping its
cards, and gets whatever the old rules left out. A card is never removed. (Repairing and refreshing the notes
already in the collection belong to the manage stage; they move there next.)
"""

from __future__ import annotations

from collections.abc import Callable

import chess
import chess.pgn

from .. import notes as notes_mod
from .. import similar, stats, statsview
from .. import target as target_mod
from ..cache import fen_key
from ..config import Config
from ..explain import card_texts
from ..follow import Decision, TreeState, follow_puzzle, trimmed
from ..model import CardSpec, Game, NoteSpec
from ..progress import Tracker
from ..puzzles import RULES, Puzzle, Store, puzzle_id
from ..select import ACCEPTED, build_card, build_punish, grade_position
from .annotate import Annotator, Unit
from .budget import Budget, Stop
from .candidates import Ledger
from .report import Reporter


def _explain(root: chess.Board, card: CardSpec) -> None:
    """Write each move's `[%why]` text on the card (see explain.card_texts)."""
    texts = card_texts(root, card)
    for c in [card.played, *card.alternatives]:
        c.why = texts.get(c.move, "")


def _from_a_tree(p: Puzzle) -> bool:
    """A note of a position inside a tree starts from that position, not from the game's first move."""
    return '[FEN "' in p.pgn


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
    ):
        """`games` newest first. `existing`: note key → PGN of the collection's notes. `make=False`
        (pre-calculating): confirm candidates and warm the cache, make and change no notes."""
        self.games = games
        self.an, self.cfg, self.store, self.ledger = analyser, cfg, store, ledger
        self.annotator, self.budget, self.report, self.tracker = annotator, budget, report, tracker
        self.existing = dict(existing or {})
        self.make = make
        self.on_note = on_note or (lambda spec: None)
        # Notes in the collection built under older rules, by note key, until they are rebuilt.
        self.stale = {
            p.key: p
            for p in ledger.known.values()
            if p.stored
            and (p.rules < RULES or (cfg.build.solution_trees and not p.trees))  # trees back on: rebuilt with them
            and p.key in self.existing
        }
        self.by_fen = stats.collect_positions(games)  # for the Notes field: matched whatever the ply
        self.notes: list[NoteSpec] = []
        self.made: set[str] = set()  # keys of the notes made in this run
        self.found = 0  # mistakes confirmed (made, or only found when `make` is off)
        self.cards = 0  # cards made in this run (what `budget.want` limits)
        self.unconfirmed = False  # a repaired note was written that only the next run can see arrived
        self.trees_cut = 0  # notes whose solution trees were cut short by the time or size limit (#116)

    def confirm(self, u: Unit, ply: int, move: str, game: Game) -> None:
        """Full-strength look at a candidate: `move`, played at `u` in `game`. When it is no good move, it makes the
        puzzle (`found` counts it)."""
        self.report.say(
            f"Ply {ply}: making a puzzle at full strength",
            f"depth {self.cfg.annotate.sf_depth}, every move",
            f"ply {ply}: a move losing {u.losses().get(move, u.loss()):.0f} %",
        )
        self.tracker.plan(1)
        game_opponent = "" if u.mine else ((game.black if game.user_is_white else game.white) or "Your opponent")
        card = build_card(
            u.board.copy(stack=False),
            ply,
            move,
            self.an,
            self.cfg,
            game_opponent,
        )
        self.tracker.advance()
        if card is None:
            return
        self.found += 1
        self.report.found()
        if self.make:
            self._add(u, game, card)
        self.report.step = ""  # report the new count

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
        """The notes of a mistake: one for every decision position of its two trees, deepest first (only with
        `build.solution_trees`), then the mistake's own. A position that is a card already is never made again.
        Stops between notes at the card limit (the mistake is found again next time and only the missing notes
        are made)."""
        similar_to = self._similar(u.board)
        if similar_to is not None:
            self._merge(similar_to, u, card.ply)
            return
        self.grow(u.board.fen(), game, card)

    def _tree_stop(self) -> bool:
        """A solution tree stops before its next position when the run's time is up or it was cancelled (#116):
        the decisions it has found are kept, and the root note is still made."""
        cancel = getattr(self.an, "cancel", None)
        return self.budget.out_of_time() or (cancel is not None and cancel.is_set())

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
        seen = {fen_key(hist.fen()), fen_key(after.fen())}
        decisions = []
        state = TreeState()  # both trees of the note share its size cap
        if self.cfg.build.solution_trees:  # off: the card plays the position out (#87), no tree, no sub-notes
            decisions = follow_puzzle(
                hist,
                card,
                self.an,
                self.cfg,
                solver=hist.turn,
                seen=seen,
                tracker=self.tracker,
                stop=self._tree_stop,
                state=state,
            )
        if second is not None and self.cfg.build.solution_trees:
            decisions += follow_puzzle(
                after,
                second,
                self.an,
                self.cfg,
                solver=after.turn,
                seen=seen,
                include_played=True,
                tracker=self.tracker,
                stop=self._tree_stop,
                state=state,
            )
        for d in sorted(decisions, key=lambda d: -d.depth):  # the leaves first, then towards the root
            self.sub_note(d, game)
            if not self.budget.between_games and self.cards >= self.budget.want:
                raise Stop()
        if state.cut:
            self.trees_cut += 1
        self._root_note(fen, game, card, second, after, timed_out=state.timed_out)

    def _root_note(
        self, fen: str, game: Game, card: CardSpec, second: CardSpec | None, after: chess.Board, timed_out: bool = False
    ) -> None:
        ply = card.ply
        key = notes_mod.puzzle_key(card.fen_key, ply)
        self._release(key)
        if second is not None and fen_key(after.fen()) in self.ledger.claimed:
            second = None  # that position is a card already
        # Each move's explanation (see explain.py), from its own line.
        # The boards keep the game's moves, for the repetition rule.
        root = after.copy()
        root.pop()
        _explain(root, card)
        if second is not None:
            _explain(after.copy(), second)
        # How many moves each card's play-out asks for (#87), from the main line before it is trimmed. Only with the
        # play-out on (no trees): its searches are for nothing otherwise.
        # A note rebuilt keeps its targets: the quick searches are not exactly repeatable, and an unchanged note
        # must not be rewritten for them. (Under new rules its best answer may differ; the old target stays then.)
        if not self.cfg.build.solution_trees:
            kept = target_mod.written(self.existing.get(key, ""))
            card.target = kept[1] if 1 in kept else target_mod.of(root, card, self.an)
            if second is not None:
                second.target = kept[2] if 2 in kept else target_mod.of(after, second, self.an)
        # A card is a move and the reply to it: what the trees hold below is the notes of its own.
        card.alternatives = [trimmed(c, 1) for c in card.alternatives]
        if second is not None:
            second.played, second.alternatives = trimmed(second.played, 1), [trimmed(c, 1) for c in second.alternatives]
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
            # A tree cut by the time limit is not finished: the note counts as built without its trees, so a later
            # run finishes it (from the cache). A tree cut by the size cap is final: a later run would cut it again.
            trees=self.cfg.build.solution_trees and not timed_out,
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
                # the record stays on the old rules (and without its trees).
                p.rules, p.trees = old.rules, old.trees and p.trees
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

    def sub_note(self, d: Decision, game: Game) -> None:
        """The note of a decision position X: find the best move there (with the opponent's reply), and punish the
        best move that is not good (the position after it). Not made when X is a card already, or when its answer
        isn't clear (`select.clear`'s rule: a move loses between `good_move` and `clear_gap`); the second card
        is left out when its position is a card already or the game is decided there."""
        key = fen_key(d.fen)
        pkey = notes_mod.puzzle_key(key, d.ply)
        old = self.stale.get(pkey)
        rebuild = old is not None and _from_a_tree(old)
        board = chess.Board(d.fen)
        user = chess.WHITE if game.user_is_white else chess.BLACK
        mine = board.turn == user
        best = d.choices[0]
        white = board.turn == chess.WHITE
        gap, good = self.cfg.select.clear_gap, self.cfg.annotate.good_move

        def lost(c) -> float:
            return max(0.0, best.score.win_pct(white) - c.score.win_pct(white))

        def mating(c) -> bool:
            return c.score.mate is not None and (c.score.mate > 0) == white  # the score is White's view

        mates = any(mating(c) for c in d.choices)
        mated = all(c.score.mate is not None and not mating(c) for c in d.choices)  # every move is mated

        def bad(c) -> bool:  # not followed (the tree's 1 %), nor a good move by `good_move` (in a mate: not mating)
            if mates:
                return c.move not in d.good and not mating(c)
            return c.move not in d.good and (mated or lost(c) > good)  # mated: every loss is 0, a shorter mate

        mistake = next((c for c in d.choices if bad(c)), None)  # the best move that is not good
        if (key in self.ledger.claimed and not rebuild) or mistake is None:
            return
        seen = self.by_fen.get(key)
        if seen is not None:  # a move that is not good and that our games played there is the better mistake
            played = [c for c in d.choices if bad(c) and c.move in seen.moves]
            if played:
                mistake = max(played, key=lambda c: seen.moves[c.move].games)
        if rebuild:  # the note keeps asking about its own mistake, whatever the games played since
            own = next((c for c in d.choices if c.move == old.played), None)
            if own is not None and not bad(own):
                return  # no mistake under these rules: the note stays as it is, not turned to another move
            mistake = own if own is not None else mistake
        # No clear answer (select.clear's rule): a move loses between good_move and the gap. The note's own mistake
        # counts too: on a card from a game the played move always loses more than min_loss (10, the gap), but
        # here it is the best move that is not good, often within the gap (and the move picked would decide).
        if gap and not mates and any(good < lost(c) < gap for c in d.choices):
            return
        loss = lost(mistake)
        best_san = board.san(chess.Move.from_uci(best.move))
        mistake_san = board.san(chess.Move.from_uci(mistake.move))
        comment = (
            f"{mistake_san} loses {loss:.0f}% win rate. {best_san} was best."
            if mine
            else f"{mistake_san} loses {loss:.0f}% win rate for your opponent here. {best_san} was best."
        )
        others = [trimmed(c, 1) for c in d.choices if c is not mistake]
        first = CardSpec(
            fen_key=key,
            ply=d.ply,
            played=trimmed(mistake, 0),
            alternatives=others,
            loss=loss,
            comment=comment,
            mine=mine,
        )
        # with the opponent's move in the stack, so a recapture is told as one
        root = chess.Board(d.before_fen) if d.before_fen else board.copy()
        if d.before_fen:
            root.push_uci(d.reply.move)
        _explain(root, first)
        self._release(pkey)
        after = board.copy(stack=False)
        after.push_uci(mistake.move)
        second = None
        if fen_key(after.fen()) not in self.ledger.claimed:
            second = build_punish(after.copy(stack=False), d.ply + 1, mistake_san, self.an, self.cfg, mine=mine)
        if second is not None:
            follow_puzzle(
                after,
                second,
                self.an,
                self.cfg,
                solver=after.turn,
                seen=set(),
                include_played=True,
                tracker=self.tracker,
                max_plies=2,
            )
            _explain(after.copy(), second)  # with the mistake in its stack: a recapture is told as one
            second.played = trimmed(second.played, 1)
            second.alternatives = [trimmed(c, 1) for c in second.alternatives]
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
            game, [], first, second, p.notes, self.cfg.annotate.inaccuracy, lead=(d.before_fen, trimmed(d.reply, 0))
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
