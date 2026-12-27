"""Runs the core's annotator in Anki: one background thread, and the notes written on Anki's side as files appear."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from pathlib import Path

from aqt import gui_hooks, mw
from aqt.operations import CollectionOp
from aqt.qt import QTimer
from aqt.utils import showInfo, showWarning, tooltip

from . import collection as kc
from . import mobile, settings
from .engine import shared
from .vendor.knightly import http, walk
from .vendor.knightly.cache import SqliteCache

log = logging.getLogger(__name__)

START_DELAY_MS = 20_000  # after the profile opens, so Anki starts at full speed


class Updater:
    def __init__(self) -> None:
        self.thread: threading.Thread | None = None
        self.cancel = threading.Event()
        self.resume = threading.Event()  # cleared while the reviewer is open: annotating and adding cards wait
        self.resume.set()
        self._sync_waiting = False
        self.history: deque[tuple[int, str]] = deque(maxlen=1000)
        self.message = "Nothing has run yet."
        self._seq = 0
        self._lock = threading.Lock()
        self._syncing = False
        self._sync_again = False
        self._fetching = False
        self.timer: QTimer | None = None

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def say(self, text: str) -> None:
        with self._lock:
            if text == self.message:
                return
            self.message = text
            self._seq += 1
            self.history.append((self._seq, time.strftime("%H:%M:%S  ") + text))

    def history_since(self, seq: int) -> list[tuple[int, str]]:
        with self._lock:
            return [h for h in self.history if h[0] > seq]

    def on_state(self, state: str) -> None:
        """Anki changed screens. Reviews get the machine to themselves; the work goes on anywhere else."""
        if state == "review":
            self.resume.clear()
            if self.running:
                self.say("Paused while you review.")
            return
        if not self.resume.is_set():
            self.resume.set()
            if self.running:
                self.say("Going on…")
        if self._sync_waiting:
            self._sync_waiting = False
            self.sync()

    def start(self, manual: bool = True) -> bool:
        """Fetch and annotate now. False if the setup is incomplete or a run is going."""
        cfg = settings.load()
        if mw.col is None or self.running:
            return False
        if not settings.configured(cfg):
            if manual:
                from .ui import open_settings

                open_settings()
            return False
        opts = settings.options(cfg)
        self.cancel = cancel = threading.Event()

        def work() -> None:
            cache = None
            try:
                settings.USER_FILES.mkdir(exist_ok=True)
                cache = SqliteCache(settings.CACHE_PATH)
                res = walk.run(
                    opts,
                    cache,
                    cancel=cancel,
                    message=self.say,
                    on_file=self._on_file,
                    force=manual,
                    resume=self.resume,
                    engine_for=lambda o: shared.per_search(o, cancel),
                )
            except http.Cancelled:
                self.say("Stopped. It goes on from here the next time.")
            except Exception as e:
                log.exception("the run failed")
                self.say(f"Failed: {e}")
                if manual:
                    text = f"Knightly Review: {e}"

                    def warn() -> None:
                        showWarning(text)

                    mw.taskman.run_on_main(warn)
            else:
                for w in res.warnings:
                    self.say(f"Warning: {w}")
                n = len(res.written)
                self.say(
                    f"Done: {n} game{'s' if n != 1 else ''} annotated." if n else "Done: no new games to annotate."
                )
            finally:
                if cache is not None:
                    cache.close()
                if self.resume.is_set():  # otherwise the reviewer has it, and closes it when it ends
                    shared.close()

        self.say("Starting…")
        self.thread = threading.Thread(target=work, name="knightly-annotate", daemon=True)
        self.thread.start()
        return True

    def stop(self, wait: float = 0) -> None:
        self.cancel.set()
        if wait and self.thread is not None:
            self.thread.join(wait)

    def _on_file(self, _path: Path) -> None:
        mw.taskman.run_on_main(self.sync)

    def sync(self) -> None:
        """Main thread: bring the notes in line with the PGN folder."""
        if mw.col is None:
            return
        if mw.state == "review":
            self._sync_waiting = True
            return
        if self._syncing:
            self._sync_again = True
            return
        opts = settings.options()
        if not opts.accounts:
            return
        cfg = settings.load()
        deck = cfg.get("deck") or "Knightly Review"
        if not mobile.downloaded(settings.MOBILE_DIR):
            self._fetch_mobile(str(cfg.get("maia_model", "")))
        folder = Path(opts.pgn_dir).expanduser()
        names = [a.name for a in opts.accounts]
        box: list[kc.Synced] = []

        def op(col):
            box.append(kc.sync(col, folder, names, deck))
            mobile.sync_media(col, settings.MOBILE_DIR)
            return box[0].changes

        def finished() -> None:
            self._syncing = False
            if self._sync_again:
                self._sync_again = False
                self.sync()

        def ok(_changes) -> None:
            cards = box[0].cards
            if box[0].reordered:
                above = (
                    "\n\nStudy this deck itself for that: the deck above it has its own order." if "::" in deck else ""
                )
                showInfo(
                    f"New cards of the deck “{deck}” now come with the most useful mistakes first: those that cost you "
                    "much, that players at your rating can avoid, that you repeat, and that are recent. You get at most "
                    "one new card per game a day.\n\nThis deck now has its own options in Anki, a copy of the ones it "
                    "had. Change its new cards per day there as you like. Reviews and your other decks are as before."
                    f"{above}\n\nYou can turn this off in Tools → Knightly Review → Settings.",
                    title="Knightly Review",
                )
            elif cards:
                tooltip(f"Knightly Review: {cards} new card{'s' if cards != 1 else ''}", period=5000)
            finished()

        def failed(e: Exception) -> None:
            log.error("could not write the notes: %s", e)
            self.say(f"Could not add the cards: {e}")
            finished()

        self._syncing = True
        CollectionOp(parent=mw, op=op).success(ok).failure(failed).run_in_background()

    def _fetch_mobile(self, maia_model: str) -> None:
        """Download Stockfish and Maia-3 for the cards on phones; a failure is tried again at the next sync."""
        if self._fetching:
            return
        self._fetching = True

        def work() -> None:
            try:
                mobile.download(settings.MOBILE_DIR, maia_model)
            except Exception:
                log.exception("Stockfish and Maia-3 for phones could not be downloaded")
            else:
                mw.taskman.run_on_main(self.sync)
            finally:
                self._fetching = False

        threading.Thread(target=work, name="knightly-mobile", daemon=True).start()

    def schedule(self) -> None:
        """(Re)start the periodic timer with the current settings."""
        if self.timer is None:
            self.timer = QTimer(mw)
            self.timer.timeout.connect(lambda: self.start(manual=False))
        self.timer.stop()
        hours = int(settings.load().get("update_every_hours", 6) or 0)
        if hours > 0:
            self.timer.start(hours * 3600 * 1000)


updater = Updater()


def _on_profile_open() -> None:
    cfg = settings.load()
    if not cfg.get("setup_done"):
        from .ui import open_settings

        QTimer.singleShot(1500, open_settings)
        return
    updater.sync()  # files edited, or written by the command line, since last time
    updater.schedule()
    if not settings.configured(cfg):  # also someone coming from a version that didn't need Maia-3
        tooltip("Knightly Review needs a few settings to go on: Tools → Knightly Review → Settings", period=8000)
        return
    if cfg.get("update_on_startup", True):
        QTimer.singleShot(START_DELAY_MS, lambda: updater.start(manual=False))


def _on_profile_close() -> None:
    if updater.timer is not None:
        updater.timer.stop()
    updater.stop(wait=5)
    shared.close()


def setup() -> None:
    gui_hooks.profile_did_open.append(_on_profile_open)
    gui_hooks.profile_will_close.append(_on_profile_close)
    gui_hooks.state_did_change.append(lambda new, _old: updater.on_state(new))
