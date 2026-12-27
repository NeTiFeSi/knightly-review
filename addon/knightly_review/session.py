"""The game of the card whose back is shown, in memory: the moves and comments the player adds and what the live analysis
finds. Nothing is written until the player saves, except that a mistake which turns out to hold loses its mark and its
card on leaving."""

from __future__ import annotations

import html
import io
import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from anki.collection import OpChanges
from aqt import gui_hooks, mw
from aqt.utils import tooltip

from . import collection as kc
from . import games
from .engine import shared
from .live import Judge, Live
from .vendor.chess import pgn as v_pgn
from .vendor.knightly import explore, http, nags, pgnfiles

log = logging.getLogger(__name__)


def send(data: dict[str, Any]) -> None:
    """To the card on screen."""
    if mw.reviewer and mw.reviewer.web:
        mw.reviewer.web.eval(f"window.KnightlyGame && window.KnightlyGame.message({json.dumps(data)})")


def parse(text: str) -> Any:
    game = v_pgn.read_game(io.StringIO(text))
    if game is None:
        raise ValueError("the PGN could not be read")
    return game


class Session:
    def __init__(self, note: Any, opts: Any, mine: bool, with_threats: bool):
        self.opts = opts
        self.nid, self.key = note.id, note["Key"]
        self.source = self.key.split("-", 1)[0]
        self.file = pgnfiles.existing(Path(opts.pgn_dir).expanduser()).get(self.key)
        self.game = self._saved()
        self.closed = False
        self.dirty = False
        self.held = explore.Held(self.game, opts.depth)
        self.told = False  # that the card on screen is about to go
        self.busy = False
        self.adding = ""  # the action being worked on, while busy
        self.waiting: list[tuple[list[str], str, str]] = []
        self.written: list[tuple[list[str], str]] = []  # comments made while busy
        self.path: list[str] = []
        self.generation = -1
        self.grower = shared.per_search(opts, threading.Event())
        self.judge = Judge(opts)
        self.live = Live(opts, explore.game_ratings(self.game.headers, self.source), mine, self)
        self.live.with_threats = with_threats

    def close(self) -> None:
        """Stop the engines. What was done can still be saved."""
        self.closed = True
        self.grower.stop()
        self.live.close()
        self.judge.close()

    def _on_main(self, do: Callable[[], None], generation: int | None = None) -> None:
        """Do it on the main thread, unless the session is closed by then or, with a `generation`, the card is at another
        position."""

        def on_main() -> None:
            if not self.closed and generation in (None, self.generation):
                do()

        mw.taskman.run_on_main(on_main)

    def _saved(self) -> Any:
        """The game as its file, or the note without one, has it now."""
        return parse(self.file.read_text(encoding="utf-8-sig") if self.file else kc.pgn_text(self.note()["PGN"]))

    def open(self, path: list[str]) -> None:
        self.path = path
        board = self._look()

        def done(future: Any) -> None:
            if self.closed or self.path != path:
                return
            try:
                data = future.result().at(board)
            except Exception:
                log.exception("the game database could not be read")
                return
            send({"type": "database", "path": path, "data": data})

        mw.taskman.run_in_background(lambda: games.index(self.opts), done, uses_collection=False)

    def _look(self) -> Any:
        board = explore.find(self.game, self.path).board()
        self.generation = self.live.look(board, explore.positions(self.game, self.opts.depth))
        return board

    def pause(self) -> None:
        """A game is being played on the card, and gets the machine to itself."""
        self.generation = self.live.pause()

    def show_threats(self, on: bool) -> None:
        if on == self.live.with_threats:
            return
        self.live.with_threats = on
        if on and self.generation >= 0:  # the search under way was begun without them
            self._look()

    def assess(self, request: int, path: list[str], moves: list[str]) -> None:
        board = explore.find(self.game, path).board()
        for uci in moves:
            board.push_uci(uci)

        def done(found: dict) -> None:
            self._on_main(lambda: send({"type": "assessed", "id": request, **found}))

        self.judge.assess(board, explore.game_ratings(self.game.headers, self.source), done)

    def add(self, path: list[str], action: str, move: str) -> None:
        if self.busy:
            self.waiting.append((path, action, move))
            if action == "move" and self.adding == "auto":  # can take a minute, and the player is waiting
                self.adding = ""
                self.grower.stop()
                self.grower = shared.per_search(self.opts, threading.Event())
            return
        copy, grower = parse(str(self.game)), self.grower
        self.busy, self.adding = True, action
        self.live.hold(True)  # what it finds meanwhile would not be shown

        def work() -> list[str]:
            return explore.expand(copy, self.source, path, action, move, self.opts, grower, grower.cancel)

        def done(future: Any) -> None:
            self.busy = False
            self.live.hold(False)
            if self.closed:
                return
            written, self.written = self.written, []
            here = self.path
            try:
                shown = future.result()
            except http.Cancelled:  # for a move of the player's, which goes first
                self.waiting.append((path, action, move))
            except Exception as e:
                log.exception("expanding %s failed", self.key)
                send({"type": "error", "error": f"Could not expand: {e}", "action": action})
            else:
                for at, text in written:
                    explore.set_comment(copy, at, text)
                # What is added by itself is not worth asking about: it comes back the next time.
                if action != "auto" and str(copy) != str(self.game):
                    self.dirty = True
                self.game = copy
                reply = {"type": "game", "pgn": str(self.game), "dirty": self.dirty}
                if action == "move":  # the rest arrives behind the player's back and moves nothing
                    reply["path"] = here = shown
                send(reply)
            self._next(here)

        mw.taskman.run_in_background(work, done, uses_collection=False)

    def _next(self, here: list[str]) -> None:
        """Go on with what waits: the player's moves first, and what the card adds by itself last, only for the position
        it is `here` at. The card asks for the others again when it comes to them."""
        self.waiting.sort(key=lambda w: {"move": 0, "auto": 2}.get(w[1], 1))
        while self.waiting:
            path, action, move = self.waiting.pop(0)
            if action != "auto" or path == here:
                return self.add(path, action, move)
            send({"type": "skipped", "path": path})

    def comment(self, path: list[str], text: str, typing: bool = False) -> None:
        """`typing`: more may follow at once, and the card needs no answer yet."""
        explore.set_comment(self.game, path, text)
        if self.busy:  # the game is about to be replaced by the one being worked on, which gets it too
            self.written.append((path, text))
        self.dirty = True
        if not typing:
            send({"type": "game", "pgn": str(self.game), "dirty": True})

    def replied(self, generation: int, moves: list) -> None:
        self._on_main(lambda: send({"type": "replies", "path": self.path, "moves": moves}), generation)

    def threatened(self, generation: int, moves: list) -> None:
        self._on_main(lambda: send({"type": "threats", "path": self.path, "moves": moves}), generation)

    def failed(self, generation: int, message: str) -> None:
        self._on_main(lambda: send({"type": "error", "error": message}), generation)

    def deepened(self, board: Any, depth: int, evals: dict, policy: list) -> None:
        def update() -> None:
            if self.busy:
                return
            epd = board.epd()
            for node in pgnfiles.nodes(self.game):
                if not node.variations:
                    continue
                there = node.board()
                if there.epd() == epd:
                    self._refresh(node, evals, explore.judge(there, evals, policy), depth)
            self._tell()

        self._on_main(update)

    def report(self, generation: int, depth: int, evals: dict, policy: list, wdl: float | None, deepening: int) -> None:
        def update() -> None:
            if self.busy:
                return
            node = explore.find(self.game, self.path)
            judged = explore.judge(node.board(), evals, policy)
            self._refresh(node, evals, judged, depth)
            send(
                {
                    "type": "live",
                    "path": self.path,
                    "depth": depth,
                    "moves": judged,
                    "wdl": wdl,
                    "deepening": deepening,
                    "pgn": str(self.game),
                }
            )
            self._tell()

        self._on_main(update, generation)

    def _refresh(self, node: Any, evals: dict, judged: list, depth: int) -> None:
        explore.refresh(node, evals, judged, explore.in_game(node), depth, floor=self.opts.depth, held=self.held)

    def _tell(self) -> None:
        """Say once that the card on screen is about to go. Not before the player leaves it: a deeper search may
        still take it back, and they may be writing a comment."""
        card = mw.reviewer.card
        if self.told or card is None or card.nid != self.nid:
            return
        found = self.held.settled().get(card.ord + 1)
        if found:
            self.told = True
            tooltip(
                f"At depth {found[0]}, the move of this card holds. Unless a deeper search takes that back, "
                "the card is removed when you leave it.",
                period=5000,
            )

    def clear(self) -> bool:
        """Main thread, on leaving the back: the mistakes that a deeper search found to hold lose their mark in the
        saved game, and their cards go. Returns whether the reviewer's card is one of them."""
        held = self.held.settled()
        if not held:
            return False
        try:
            retired = self._retire(held)
        except Exception as e:
            log.exception("%s: a mistake that holds could not be cleared", self.key)
            tooltip(f"Could not remove the card of a move that holds: {html.escape(str(e))}")
            return False
        log.info("%s: ply → (depth, mark) that hold: %s; cards removed: %s", self.key, held, retired.cards)
        n = len(retired.cards)
        card = mw.reviewer.card
        here = card is not None and card.id in retired.cards
        if here:
            tooltip("The move of this card turned out to hold: the card is removed.", period=5000)
        elif n:
            others = "Another mistake of that game holds" if n == 1 else f"{n} other mistakes of that game hold"
            tooltip(f"{others}: {'its card is' if n == 1 else 'their cards are'} removed.")
        if not here and card is not None and card.nid == self.nid:
            card.load()
        return here

    def _retire(self, held: dict[int, tuple[int, int]]) -> kc.Retired:
        """The saved game is otherwise left as it is, and only the cards of marks it has go, or the next sync would
        bring them back."""
        saved = self._saved()
        at = {n.ply(): n for n in saved.mainline()}
        plies = []
        for move in self.game.mainline():
            there = at.get(move.ply())
            if move.ply() not in held or there is None or there.move != move.move or not there.nags & nags.BAD:
                continue
            explore.clear(there, move, *held[move.ply()])
            plies.append(move.ply())
        if not plies:
            return kc.Retired(changes=OpChanges(), cards=[])
        text = str(saved) + "\n"
        if self.file:
            pgnfiles.replace(self.file, text)
        retired = kc.retire(mw.col, self.nid, text, plies, filed=self.file is not None)
        mw.update_undo_actions()
        gui_hooks.operation_did_execute(retired.changes, mw.reviewer)  # the browser, the sync button; not the reviewer
        return retired

    def note(self) -> Any:
        return mw.col.get_note(self.nid)

    def save(self) -> None:
        text = str(self.game) + "\n"
        if self.file:
            pgnfiles.replace(self.file, text)
        note = self.note()
        note["PGN"] = kc.pgn_field(text)
        # Not as a CollectionOp: the reviewer would answer the change by going back to the front.
        mw.col.update_note(note)
        card = mw.reviewer.card
        if card is not None and card.nid == self.nid:
            card.load()
        self.dirty = False
        tooltip("Analysis saved")
