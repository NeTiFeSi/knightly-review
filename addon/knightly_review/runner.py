"""Hosts the stages' supervisor (core/knightly/supervisor.py) in Anki, and writes what they make.

The stages run on threads of their own with no collection access, so reviewing stays responsive; they are
stopped when the profile closes. Two things need the collection, on the main thread:

- the notes already in it, which the stages ask for (`_existing`);
- the outbox, where the build and manage stages put the notes they make and the notes to suspend: a timer
  drains it every few seconds, each batch one undo step (kc.RunWriter). What is left there when the profile
  closes is written the next time it opens, also when the settings are incomplete (no stage runs then). An
  item that can't be written doesn't hold up the others: it is tried again a few times, then dropped (the
  stages make its note again).

The companion daemon (`knightly daemon --addon <this folder>`) may run the stages on the same cache while Anki
is closed. It has no collection, so the add-on publishes the collection's notes into the cache whenever it reads
them, and with every drain. While Anki runs, the add-on has the turn (supervisor.Turn) and the daemon waits.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from aqt import gui_hooks, mw
from aqt.operations import CollectionOp
from aqt.qt import QTimer
from aqt.utils import showWarning, tooltip

from . import collection as kc
from . import settings
from .vendor.knightly import newcards, trained
from .vendor.knightly.cache import SqliteCache
from .vendor.knightly.config import Config
from .vendor.knightly.engine.broker import Lease, Pool
from .vendor.knightly.http import Cancelled
from .vendor.knightly.model import NoteSpec
from .vendor.knightly.progress import Tracker, legacy_listener
from .vendor.knightly.supervisor import NOTE, STAGES, SUSPEND, Context, Outcome, StageState, Supervisor, Turn

log = logging.getLogger(__name__)

Listener = Callable[[str, int, int, str], None]
LABELS = {
    "extract": "Games",
    "manage": "Notes",
    "annotate": "Annotating",
    "select": "Candidates",
    "build": "Puzzles",
    "study": "Other players",
}
DRAIN_MS = 3000
DRAIN_TRIES = 3  # an outbox item that fails this many times is dropped
START_DELAY_MS = 20_000  # after the profile opens, so Anki starts at full speed


class Host:
    def __init__(self) -> None:
        self.sup: Supervisor | None = None
        self.cache: SqliteCache | None = None
        self.pool: Pool | None = None
        self.listeners: list[Listener] = []
        self.last: tuple[str, int, int, str] = ("idle", 0, 0, "Nothing has run yet.")
        self.positions: tuple[int, int, str] = (0, 0, "")
        # Everything the stages reported, for the progress window's log (also what happened before it was
        # opened). Entries are (sequence number, line) so a reader can pick up only the new ones.
        self.history: deque[tuple[int, str]] = deque(maxlen=1000)
        self._seq = 0
        self._logged = ""
        self._lock = threading.Lock()
        self.tracker = Tracker()  # the stage the progress window shows: the one that started last
        self._last_emit = 0.0
        self._pending = False
        self.drainer: QTimer | None = None
        self._draining = False
        self._wrote: kc.RunWriter | None = None
        self._fails: dict[int, int] = {}  # outbox seq → failed writes
        self._retry_at = 0.0  # after a failed drain, the next try waits until then (monotonic)
        self._drain_failures = 0
        self._warn_until = 0.0  # a stage failing before then is shown in a dialog (an update the user asked for)
        self.finished: dict[str, float] = {}  # stage → when its last run ended (time.time())

    # --- what the progress window reads
    @property
    def running(self) -> bool:
        return self.sup is not None and self.sup.busy

    @property
    def keeping(self) -> bool:
        return self.sup is not None and self.sup.keeping

    def log(self, line: str) -> None:
        with self._lock:
            self._seq += 1
            self.history.append((self._seq, time.strftime("%H:%M:%S  ") + line))

    def history_since(self, seq: int) -> list[tuple[int, str]]:
        with self._lock:
            return [h for h in self.history if h[0] > seq]

    # progress → listeners, always on the main thread, at most every 0.2 s; the last report of a
    # burst is still delivered.
    def _emit(self, stage: str, done: int, total: int, msg: str, force: bool = False) -> None:
        now = time.monotonic()
        if stage == "positions":
            self.positions = (done, total, msg)
        else:
            self.last = (stage, done, total, msg)
            if msg and msg != self._logged:
                self._logged = msg
                self.log(msg)
        if force or (now - self._last_emit >= 0.2 and not self._pending):
            self._last_emit = now
            mw.taskman.run_on_main(self._deliver)
        elif not self._pending:
            self._pending = True
            mw.taskman.run_on_main(lambda: QTimer.singleShot(200, self._deliver))

    def _deliver(self) -> None:
        self._pending = False
        self._last_emit = time.monotonic()
        for f in list(self.listeners):
            f(*self.last)

    # --- the supervisor
    def open(self) -> None:
        """The cache, and the timer that drains its outbox (with or without the stages)."""
        if mw.col is None:
            return
        if self.cache is None:
            self.cache = SqliteCache(settings.CACHE_PATH)
            self.publish_now()
        self._start_drainer()

    def publish_now(self) -> None:
        """Main thread: publish the collection's notes for the daemon (at start, and as the profile closes:
        notes deleted meanwhile are made again, the daemon's way too)."""
        try:
            if mw.col is not None:
                self._publish(kc.existing_notes(mw.col))
                self._publish_queue()
        except Exception:
            log.exception("could not publish the collection's notes")

    def launch(self, fetch: bool = True) -> bool:
        """Start the stages with the current settings (`fetch`: and fetch games, when the settings say so)."""
        if self.sup is not None or mw.col is None:
            return self.sup is not None
        cfg = settings.load()
        if not settings.configured(cfg):
            return False
        core = _core_config(cfg)
        self.open()
        assert self.cache is not None
        self.pool = Pool(core, lease=Lease(self.cache))
        ctx = Context(
            core, self.cache, self.pool, threading.Event(), existing=self._existing, dismissed=self._dismissed
        )
        self.sup = Supervisor(ctx, on_start=self._on_start, on_done=self._on_done, turn=Turn(self.cache, first=True))
        self.sup.start(fetch=fetch)
        return True

    def _stop_stages(self, wait: float) -> None:
        sup, self.sup = self.sup, None
        if sup is not None:
            sup.stop(wait=wait)
        if self.pool is not None:
            self.pool.close()
            self.pool = None

    def shutdown(self, wait: float = 5) -> None:
        self._stop_stages(wait)
        if self.drainer is not None:
            self.drainer.stop()
            self.drainer = None
        if self.cache is not None:
            self.cache.close()
            self.cache = None

    def start(self, manual: bool = True) -> bool:
        """Fetch games now, and every stage after it. Returns False if setup is incomplete."""
        if mw.col is None:
            return False
        cfg = settings.load()
        if not settings.configured(cfg):
            if manual:
                from .ui import open_settings

                open_settings(first_run=not cfg.get("setup_done"))
            return False
        if self.sup is None and not self.launch():
            return False
        assert self.sup is not None
        if manual:
            self._warn_until = time.monotonic() + 3600
            self.sup.update()
        else:
            self.sup.trigger("extract")
        self._emit("start", 0, 0, "Starting…", force=True)
        return True

    def run(self, name: str) -> bool:
        """Run one stage now (and the stages after it when it has something new)."""
        if self.sup is None and not self.launch():
            return False
        assert self.sup is not None
        self.sup.trigger(name, manual=True)
        return True

    def stages(self) -> list[tuple[str, str, StageState | None]]:
        """(name, label, state) of each stage, in order; the state is None before the stages started."""
        states = self.sup.state if self.sup is not None else {}
        return [(name, LABELS[name], states.get(name)) for name in STAGES]

    def stop(self, wait: float = 0) -> None:
        """Cancel what the stages are doing now (they stay ready for their next run)."""
        sup = self.sup
        if sup is None:
            return
        self._emit("done", 0, 0, "Cancelling…", force=True)
        self._warn_until = 0.0

        def cancel() -> None:
            sup.cancel_running()
            self._emit("done", 0, 0, "Stopped.", force=True)

        th = threading.Thread(target=cancel, name="knightly-cancel", daemon=True)
        th.start()
        if wait:
            th.join(wait)

    def reschedule(self) -> None:
        """The settings changed. Running stages finish with the old ones; the next runs use the new ones, and
        the stages they concern run again. Incomplete settings stop the stages; completed ones start them."""
        if mw.col is None:
            return
        cfg = settings.load()
        if not settings.configured(cfg):
            self._stop_stages(wait=0)  # the threads end at their next search or download
            self.open()
            return
        if self.sup is None:
            self.launch(fetch=False)  # the settings dialog asks whether to fetch now
        else:
            self.sup.reconfigure(_core_config(cfg))

    def card_settings_changed(self) -> None:
        """The note types may have changed (the card's settings saved, or a sync): when the play-out setting now
        asks for (or against) solution trees, the running stages get it. Nothing else is reset."""
        if mw.col is None:
            return
        core = _core_config(settings.load())  # stores the play-out's choice for the daemon, stages running or not
        sup = self.sup
        if sup is not None and sup.ctx.cfg.build.solution_trees != core.build.solution_trees:
            sup.reconfigure(core)

    def _existing(self) -> dict[str, str] | None:
        """Stage thread: the collection's Knightly notes, read on the main thread (None: no collection)."""

        def get() -> dict[str, str] | None:
            notes = kc.existing_notes(mw.col) if mw.col is not None else None
            self._publish(notes)
            self._publish_queue()
            return notes

        return self._on_main(get)

    def _dismissed(self) -> frozenset[str]:
        """Stage thread: the keys of the puzzles dismissed on a card (#99), read on the main thread."""
        return self._on_main(lambda: frozenset(kc.dismissed_keys(mw.col)) if mw.col is not None else frozenset())

    def _on_main(self, read: Callable[[], Any]) -> Any:
        """Run `read` on the main thread and wait for its result here; raises Cancelled when the profile closes."""
        box: list = []
        done = threading.Event()

        def get() -> None:
            try:
                box.append(read())
            except Exception as e:  # raised again in the stage's thread
                log.exception("could not read the collection")
                box.append(e)
            finally:
                done.set()

        mw.taskman.run_on_main(get)
        while not done.wait(0.2):
            sup = self.sup
            if sup is None or sup.ctx.cancel.is_set():  # the profile is closing: the main thread may wait for us
                raise Cancelled()
        if isinstance(box[0], Exception):
            raise box[0]
        return box[0]

    def _publish_queue(self) -> None:
        """Main thread: the deck's queue of new cards, which sets how many the build makes (`newcards.py`)."""
        if mw.col is not None and self.cache is not None:
            newcards.publish(self.cache, kc.new_queue(mw.col, settings.load().get("deck") or kc.MODEL))

    def _publish(self, notes: dict[str, str] | None) -> None:
        """Main thread: the collection's notes, for the daemon. Not while a drain writes (its own publishing,
        with the notes it wrote, would be overwritten by this older reading)."""
        cache = self.cache
        if notes is None or cache is None or self._draining:
            return
        if cache.published_notes() != notes:
            cache.publish_notes(notes)

    def _on_start(self, name: str, tracker: Tracker) -> None:
        label = LABELS[name]
        self.tracker = tracker
        tracker.listen(
            legacy_listener(lambda stage, d, t, msg: self._emit(stage, d, t, f"{label}: {msg}" if msg else msg))
        )

    def _on_done(self, name: str, out: Outcome | None, error: str) -> None:
        label = LABELS[name]
        self.finished[name] = time.time()
        if error == "cancelled":
            self._emit("done", 0, 0, f"{label}: cancelled.", force=True)
        elif error:
            self._emit("error", 0, 0, f"{label} failed: {error}", force=True)
            if time.monotonic() < self._warn_until:  # an update the user asked for: say it failed
                self._warn_until = 0.0
                mw.taskman.run_on_main(lambda: showWarning(f"Knightly Review: {label} failed:\n{error}"))
        elif out is not None:
            text = out.summary + (" Warnings: " + "; ".join(out.warnings) if out.warnings else "")
            self._emit("done", 1, 1, f"{label}: {text}", force=True)
            if out.notes:
                mw.taskman.run_on_main(self.drain)
            if name == "extract":  # new games: did the user meet a trained pattern in them?
                mw.taskman.run_on_main(self._check_trained)

    def _check_trained(self) -> None:
        """Main thread: the games not checked yet are checked against the trained cards (#97). Repeated mistakes are
        tagged, and only then are the games marked as checked; the update's progress window says what was found."""
        if mw.col is None or self.cache is None:
            return
        try:
            games = trained.new_games(self.cache)
            cards = kc.trained_cards(mw.col) if games else []
            checked = [(g, trained.find(g, cards)) for g in games]
            found = sum(1 for _game, events in checked for e in events if e.kind == trained.FOUND)
            repeated = {e.key for _game, events in checked for e in events if e.kind == trained.REPEATED}
            kc.tag_repeated(mw.col, repeated)
            lines: dict[str, list[str]] = {}
            for game, events in checked:
                for e in events:
                    lines.setdefault(e.key, []).append(trained.line(game.end_ts, e.kind))
            # The cache first: a failure after this leaves the lines out, never written twice (the next update
            # would check these games again and append their lines again).
            trained.record(self.cache, checked)
            trained.mark_checked(self.cache, games)
            kc.add_trained_lines(mw.col, lines)
        except Exception:
            log.exception("could not check the trained patterns")
            return
        if not found and not repeated:
            return
        text = f"{found} trained card{'s' if found != 1 else ''} came up again in your games"
        if repeated:
            text += f"; {len(repeated)} repeated mistake{'s' if len(repeated) != 1 else ''} tagged {kc.REPEATED_TAG}"
        self._emit("done", 1, 1, text, force=True)

    # --- the outbox → the collection
    def _start_drainer(self) -> None:
        if self.drainer is None:
            self.drainer = QTimer(mw)
            self.drainer.timeout.connect(self.drain)
            self.drainer.start(DRAIN_MS)
        self.drain()

    def add_samples(self, done: Callable[[int], None], failed: Callable[[Exception], None]) -> None:
        """The sample puzzles (#92), written as a drain would be: never at the same time as one (both make the note
        type on a new profile, and each merges the undo entries since its own start), so a drain under way first
        ends. `done(deck id)` / `failed(error)`: on the main thread."""
        if self._draining:
            QTimer.singleShot(300, lambda: self.add_samples(done, failed))
            return
        self._draining = True

        def ok(changes) -> None:
            self._draining = False
            try:  # the note type may be new: as after a drain
                self.card_settings_changed()
            except Exception:
                log.exception("could not apply the card settings")
            done(changes.id)

        def fail(e: Exception) -> None:
            self._draining = False
            failed(e)

        CollectionOp(parent=mw, op=kc.add_samples).success(ok).failure(fail).run_in_background()

    def drain(self) -> None:
        """Write what waits in the outbox into the collection, as one undo step (main thread)."""
        cache = self.cache
        if self._draining or cache is None or mw.col is None or time.monotonic() < self._retry_at:
            return
        items = cache.outbox()
        if not items:
            return
        self._draining = True
        deck = settings.load().get("deck") or kc.MODEL
        written: list[int] = []
        dropped: dict[int, str] = {}  # seq → what was given up on

        def write(col):
            kc.ensure_installed(col)
            writer = kc.RunWriter(col, deck)
            for seq, kind, data in items:
                try:
                    if kind == NOTE:
                        writer.add(NoteSpec(**data))
                    elif kind == SUSPEND:
                        writer.suspend(data)
                    written.append(seq)
                except Exception as e:  # this item only: the others are still written
                    log.exception("could not write outbox item %s", seq)
                    self._fails[seq] = self._fails.get(seq, 0) + 1
                    if self._fails[seq] >= DRAIN_TRIES:
                        dropped[seq] = f"{data.get('key', kind) if isinstance(data, dict) else kind}: {e}"
            changes = writer.finish()
            published = cache.published_notes()  # the daemon's view: with the notes written now
            if published is not None:
                published.update({d["key"]: d["pgn"] for seq, kind, d in items if kind == NOTE and seq in written})
            cache.outbox_done([*written, *dropped], notes=published)
            self._wrote = writer
            return changes

        def ok(_changes) -> None:
            self._draining = False
            self._drain_failures, self._retry_at = 0, 0.0
            for seq in [*written, *dropped]:
                self._fails.pop(seq, None)
            try:
                self._publish_queue()  # the notes written are in the deck now, not in the outbox
            except Exception:
                log.exception("could not read the deck's new cards")
            try:  # the note type may have been made now, or its settings synced
                self.card_settings_changed()
            except Exception:
                log.exception("could not read the card's settings")
            for d in dropped.values():
                self._emit("error", 0, 0, f"Gave up on writing a note ({d}); it will be made again.", force=True)
            new_cards = sum(d.get("new_cards", 0) for seq, kind, d in items if kind == NOTE and seq in written)
            suspended = self._wrote.suspended if self._wrote is not None else 0
            parts = []
            if new_cards:
                parts.append(f"{new_cards} new card{'s' if new_cards != 1 else ''}")
            if suspended:
                parts.append(f"{suspended} card{'s' if suspended != 1 else ''} of out-of-date notes suspended")
            if parts:
                tooltip("Knightly Review: " + ", ".join(parts), period=5000)
                self.log("Written into the collection: " + ", ".join(parts) + ".")

        def failed(e: Exception) -> None:
            self._draining = False
            self._drain_failures += 1  # tried again later, waiting longer each time (up to 5 minutes)
            self._retry_at = time.monotonic() + min(300, DRAIN_MS / 1000 * 2**self._drain_failures)
            log.error("could not write the notes: %s", e)
            if self._drain_failures == 1:
                self._emit("error", 0, 0, f"Could not add the cards: {e}", force=True)

        CollectionOp(parent=mw, op=write).success(ok).failure(failed).run_in_background()


def _core_config(cfg: dict) -> Config:
    """The core's settings, plus what the card's own settings decide: with the play-out on (#87) in the note type
    the update writes into (MODEL, synced with the collection) the cards need no solution trees."""
    if mw.col is not None:
        trees = not kc.new_notes_play_out(mw.col)
        if cfg.get("solution_trees", True) != trees:
            cfg = {**cfg, "solution_trees": trees}
            settings.save(cfg)  # stored too: the daemon (`knightly daemon`) reads the add-on's stored settings
    return settings.core_config(cfg)


updater = Host()


def _on_profile_open() -> None:
    cfg = settings.load()
    try:  # card templates and styling of a new add-on version reach the collection now, not at the next update
        if mw.col is not None and mw.col.models.by_name(kc.MODEL) is not None:
            changes = kc.ensure_installed(mw.col)
            if changes:
                updater.log("Card templates: " + "; ".join(changes))
    except Exception:
        log.exception("could not set up the collection")
    if not cfg.get("setup_done"):
        from .ui import open_settings

        QTimer.singleShot(1500, lambda: open_settings(first_run=True))
    else:  # the outbox is written also when the settings are incomplete
        QTimer.singleShot(START_DELAY_MS, updater.launch if settings.configured(cfg) else updater.open)


def _on_profile_close() -> None:
    kc.forget_engine_errors()  # another profile reports its own
    updater.publish_now()
    updater.shutdown(wait=5)


def _on_sync() -> None:
    """The play-out may have been turned on or off on another device: the trees follow the note type's settings
    (and the add-on's engine files; this device puts them in its media at the next start or write of notes)."""
    try:
        updater.card_settings_changed()
    except Exception:
        log.exception("could not read the card's settings after a sync")


def setup() -> None:
    gui_hooks.profile_did_open.append(_on_profile_open)
    gui_hooks.profile_will_close.append(_on_profile_close)
    gui_hooks.sync_did_finish.append(_on_sync)
