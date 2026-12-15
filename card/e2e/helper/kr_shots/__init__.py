"""Test-only add-on for the README screenshots (card/e2e/screenshots.mjs). NOT part of Knightly Review.

Install it in the isolated test profile only (symlink into its addons21/). It listens on
127.0.0.1:8767 and, on `GET /shot?what=settings|engine|progress|live|stats[&wait=ms]&file=/abs/path.png`, opens that
Knightly Review window with sample data and saves a picture of it (Qt's own widget.grab(), so no
screen capture and no window decorations).
"""

import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from aqt import gui_hooks, mw

PORT = 8767
log = logging.getLogger(__name__)

SAMPLE_LOG = [
    "Fetching games from Lichess…",
    "12 new games from Lichess, 3 from Chess.com",
    "Collecting the positions of 15 games…",
    "Ply 3, your moves: analysing 15 positions at depth 13",
    "Ply 4, your moves: analysing 14 positions at depth 13",
    "Ply 5, your moves: analysing 12 positions at depth 13",
]

SAMPLE_CONFIG = {  # what the settings window shows in the README: the defaults, with made-up names
    "accounts": [
        {"source": "lichess", "name": "your-lichess-name", "role": "me"},
        {"source": "chesscom", "name": "your-chesscom-name", "role": "me"},
    ],
    "deck": "Knightly Review",
    "stockfish_path": "/usr/bin/stockfish",
    "sf_depth": 13,
    "threads": 0,
    "hash_mb": 64,
}


def _make(what: str):
    from knightly_review import ui
    from knightly_review.runner import updater

    if what == "stats":  # the real statistics of the test profile's games
        from knightly_review.stats_window import StatsWindow

        return StatsWindow(mw)
    if what in ("settings", "welcome"):  # welcome: the first-run window, with its Start with profile
        from knightly_review import settings

        real = settings.load
        settings.load = lambda: {**real(), **SAMPLE_CONFIG, "analysis_minutes": 10, "max_new_cards": 10}
        try:
            return ui.SettingsDialog(mw, first_run=what == "welcome")
        finally:
            settings.load = real
    if what == "engine":
        return ui.EngineDialog(mw)
    if what == "samples":  # the progress window of a profile with no cards yet, its stages set up (an account
        # configured): it offers the sample puzzles
        ui.show_progress()
        ui._progress._update_offer()
        return ui._progress
    if what == "live":  # a real update on the test profile's settings, grabbed while it runs
        ui.start_update()
        return ui._progress
    if what == "progress":
        # A run in the middle of ply 5, as the real tracker reports it: about 3.7 s per position at depth 13.
        from knightly_review.vendor.knightly.progress import Tracker

        now = [0.0]
        t = updater.tracker = Tracker(clock=lambda: now[0])
        fen = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 5 4"
        step = "Ply 5, your moves: analysing 12 positions at depth 13"
        message = f"{step} (7 of 20 cards made · 6 min left)"
        updater.last = ("analyse", 7, 20, message)
        t.engine("stockfish", "Stockfish 19", True)
        t.plies(5, 38)
        t.found(7, 20)
        t.budget(6.0)
        t.stage("analyse", message, total=12, unit="positions", step="depth 13")
        for _ in range(7):
            t.search_start("stockfish", fen, 5, 28, 13)
            now[0] += 3.7
            t.search_end("stockfish", ms=3700)
            t.advance()
        t.position("ply 5: position 8 of 12")
        t.search_start("stockfish", fen, 5, 28, 13)
        t.search_progress("stockfish", depth=10, nodes=3_000_000, nps=1_400_000, ms=2100)
        for line in SAMPLE_LOG:
            updater.log(line)
        return ui.ProgressWindow(mw)
    raise ValueError(what)


def _tidy(w) -> None:
    """English button labels whatever the system language, and no home folder in the picture."""
    import os

    from aqt.qt import QDialogButtonBox, QLabel

    home = os.path.expanduser("~")
    for bb in w.findChildren(QDialogButtonBox):
        for b, text in (
            (QDialogButtonBox.StandardButton.Save, "Save"),
            (QDialogButtonBox.StandardButton.Ok, "OK"),
            (QDialogButtonBox.StandardButton.Cancel, "Cancel"),
        ):
            btn = bb.button(b)
            if btn:
                btn.setText(text)
    for lab in w.findChildren(QLabel):
        if home in lab.text():
            lab.setText(lab.text().replace(home, "~").replace("Anki2-knightly-test", "Anki2"))
    w.resize(max(w.width(), 560), 10)
    w.adjustSize()
    w.resize(max(w.width(), 560), w.height())


def _grab(what: str, file: str, done: dict, wait: int = 1500) -> None:
    try:
        w = _make(what)
        w.show()
        w.raise_()
        if what != "stats":  # its size is its own: the page scrolls
            _tidy(w)

        def snap() -> None:
            try:
                done["ok"] = w.grab().save(file)
            finally:
                w.close()
                done["event"].set()

        # Give it a moment to lay out and for background scans (the engine search) to finish.
        mw.progress.single_shot(wait, snap)
    except Exception as e:
        log.exception("could not take the picture of %s", what)
        done["error"] = repr(e)
        done["event"].set()


def _on_main(fn):
    """`fn()` on the main thread, waited for."""
    box = {"event": threading.Event()}

    def run() -> None:
        try:
            box["value"] = fn()
        finally:
            box["event"].set()

    mw.taskman.run_on_main(run)
    box["event"].wait(10)
    return box.get("value")


_win = None  # the window `/win?op=open` left on screen, for the documentation videos


def _win_op(op: str, q: dict) -> str:
    """`/win?op=open&what=settings|engine|progress`, `op=page&name=Engine` (a settings page), `op=close`: a real window
    left on screen, to be recorded (the videos in docs/video)."""
    global _win
    if op == "open":
        if _win is not None:
            _win.close()
        _win = _make(q["what"])
        _tidy(_win)
        if q["what"] in ("settings", "welcome"):
            _win.resize(1100, 640)
        _win.show()
        _win.raise_()
        _win.activateWindow()
        return "ok"
    if _win is None:
        return "no window"
    if op == "page":
        lst = _win.page_list
        for row in range(lst.count()):
            if lst.item(row).text() == q["name"]:
                lst.setCurrentRow(row)
                return "ok"
        return "no such page"
    if op == "close":
        _win.close()
        _win = None
        return "ok"
    return "unknown op"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/win":
            body = (_on_main(lambda: _win_op(q.get("op", ""), q)) or "failed").encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/click" and q.get("what") == "samples":
            self._click_samples()
            return
        if u.path != "/shot" or "what" not in q or "file" not in q:
            self.send_response(404)
            self.end_headers()
            return
        done = {"event": threading.Event()}
        wait = int(q.get("wait", 1500))
        mw.taskman.run_on_main(lambda: _grab(q["what"], q["file"], done, wait))
        done["event"].wait(30 + wait / 1000)
        body = ("ok" if done.get("ok") else done.get("error", "failed")).encode()
        self.send_response(200 if done.get("ok") else 500)
        self.end_headers()
        self.wfile.write(body)

    def _click_samples(self) -> None:
        """Press the progress window's sample button, as a new user would (`offered`: it was shown)."""
        done = {"event": threading.Event()}

        def click() -> None:
            try:
                from knightly_review import ui

                ui.show_progress()
                ui._progress._update_offer()
                btn = ui._progress.sample_btn
                done["offered"] = btn.isVisible()
                if done["offered"]:
                    btn.click()
            finally:
                done["event"].set()

        mw.taskman.run_on_main(click)
        done["event"].wait(30)
        if done.get("offered"):  # the click starts a background op: answer once the samples are there
            from knightly_review import collection

            end = time.monotonic() + 30
            while time.monotonic() < end and not _on_main(
                lambda: mw.col is not None and collection.has_samples(mw.col)
            ):
                time.sleep(0.2)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"offered" if done.get("offered") else b"not offered")

    def log_message(self, *a) -> None:
        pass


def _start() -> None:
    try:
        srv = HTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()


gui_hooks.profile_did_open.append(_start)
