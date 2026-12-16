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


def _top(cls: str):
    """The visible top-level window of class `cls` (a dialog the add-on or Anki opened itself)."""
    from aqt.qt import QApplication

    for w in QApplication.topLevelWidgets():
        if type(w).__name__ == cls and w.isVisible():
            return w
    return None


def _press(text: str) -> str:
    """Click the button labelled `text` (ignoring & accelerators) in the front dialog. Standard buttons are labelled
    by Qt in the system's language, so they are also found by their role (Save, OK, Close, Yes, Cancel)."""
    from aqt.qt import QApplication, QDialogButtonBox, QMessageBox, QPushButton, QTimer

    roles = {
        "Save": QDialogButtonBox.StandardButton.Save,
        "OK": QDialogButtonBox.StandardButton.Ok,
        "Close": QDialogButtonBox.StandardButton.Close,
        "Yes": QDialogButtonBox.StandardButton.Yes,
        "Cancel": QDialogButtonBox.StandardButton.Cancel,
    }
    w = QApplication.activeModalWidget() or QApplication.activeWindow()
    if w is None:
        return "no window"
    for b in w.findChildren(QPushButton):
        if b.text().replace("&", "") == text and b.isVisible() and b.isEnabled():
            QTimer.singleShot(0, b.click)  # later: a click may open a dialog that blocks until answered
            return "ok"
    role = roles.get(text)
    if role is not None:
        boxes = w.findChildren(QDialogButtonBox) + ([w] if isinstance(w, (QMessageBox, QDialogButtonBox)) else [])
        for box in boxes:
            b = box.button(role)
            if b is not None and b.isVisible() and b.isEnabled():
                QTimer.singleShot(0, b.click)  # later: a click may open a dialog that blocks until answered
                return "ok"
    return f"no button {text!r} in {type(w).__name__}"


def _do(op: str, q: dict) -> str:
    """The steps of the install-to-first-review video (docs/video/full-walkthrough): the same things a user does in
    Anki's own windows, done in code (Wayland gives no way to move the real pointer). Main thread."""
    from aqt import dialogs
    from aqt.qt import QTimer

    if op == "addons-open":
        dialogs.open("AddonsDialog", mw.addonManager)
        return "ok"
    if op == "addons-install":  # what "Install from file…" runs once a file is chosen, and then the list is redrawn
        from aqt.addons import installAddonPackages

        def install() -> None:
            dlg = _top("AddonsDialog")
            installAddonPackages(mw.addonManager, [q["file"]], parent=dlg or mw, advise_restart=True)
            if dlg is not None:
                dlg.redrawAddons()

        QTimer.singleShot(0, install)
        return "ok"
    if op == "maximize":  # a new profile has no saved window size: fill the screen as a user's Anki does
        mw.showMaximized()
        return "ok"
    if op == "getaddons-open":  # Tools > Add-ons > Get Add-ons…: its dialog runs its own loop, so open it later
        from aqt.addons import GetAddons

        QTimer.singleShot(0, lambda: GetAddons(_top("AddonsDialog")))
        return "ok"
    if op == "welcome-open":  # the window the add-on opens by itself at a first start
        from knightly_review import ui

        QTimer.singleShot(0, lambda: ui.open_settings(first_run=True))
        return "ok"
    if op == "close":  # the window's own X, for dialogs with no Close button
        w = _top(q["cls"])
        if w is None:
            return f"no {q['cls']} open"
        QTimer.singleShot(0, w.close)
        return "ok"
    if op == "press":
        return _press(q["text"])
    if op == "page":
        dlg = _top("SettingsDialog")
        if dlg is None:
            return "no settings window"
        for row in range(dlg.page_list.count()):
            if dlg.page_list.item(row).text() == q["name"]:
                dlg.page_list.setCurrentRow(row)
                return "ok"
        return "no such page"
    if op == "status":
        import json

        from knightly_review import settings
        from knightly_review.runner import updater

        cfg = settings.load()
        return json.dumps(
            {
                "notes": len(mw.col.find_notes("tag:knightly")) if mw.col else 0,
                "settings": _top("SettingsDialog") is not None,
                "decks": [d.name for d in mw.col.decks.all_names_and_ids()],
                "progress_window": _top("ProgressWindow") is not None,
                "busy": bool(updater.running or updater.keeping),
                "log_lines": len(updater.history),
                "accounts": [a.get("name") for a in cfg.get("accounts", [])],
                "threads": cfg.get("threads"),
                "hash_mb": cfg.get("hash_mb"),
            }
        )
    if op == "bury-guess":  # the other player's guess cards wait a day: the video reviews the user's own puzzle
        ids = mw.col.find_cards("tag:knightly::guess")
        if ids:
            mw.col.sched.bury_cards(ids)
        return str(len(ids))
    if op == "study":
        did = mw.col.decks.id_for_name(q["deck"])
        if not did:
            return "no such deck"
        mw.col.decks.set_current(did)
        mw.moveToState("review")
        return "ok"
    if op == "quit":
        QTimer.singleShot(0, mw.close)
        return "ok"
    return "unknown op"


def _set_engine(threads: int, hash_mb: int) -> str:
    """The Engine page's Threads and Hash, raised in steps so the spin boxes are seen counting up."""
    dlg = _on_main(lambda: _top("SettingsDialog"))
    if dlg is None:
        return "no settings window"
    for v in range(1, threads + 1):
        _on_main(lambda v=v: dlg.threads.setValue(v))
        time.sleep(0.1)
    time.sleep(0.5)
    start = _on_main(lambda: dlg.hash.value())
    steps = 24
    for i in range(1, steps + 1):
        _on_main(lambda i=i: dlg.hash.setValue(round((start + (hash_mb - start) * i / steps) / 64) * 64))
        time.sleep(0.06)
    return "ok"


def _guarded(op: str, q: dict) -> str:
    try:
        return _do(op, q)
    except Exception as e:  # noqa: BLE001  (reported to the script, which stops with it)
        import traceback

        return "error: " + traceback.format_exc()[-400:] + repr(e)


def _type_code(text: str) -> str:
    """Type `text` into the Get Add-ons dialog's code field, one character at a time."""
    dlg = _on_main(lambda: _top("GetAddons"))
    if dlg is None:
        return "no Get Add-ons dialog"
    for i in range(1, len(text) + 1):
        _on_main(lambda i=i: dlg.form.code.setText(text[:i]))
        time.sleep(0.12)
    return "ok"


def _type_account(row: int, source: str, name: str, role: str = "me") -> str:
    """Pick the site of an accounts-table row and type the name one letter at a time."""
    dlg = _on_main(lambda: _top("SettingsDialog"))
    if dlg is None:
        return "no settings window"

    def choose() -> None:
        combo = dlg.accounts.table.cellWidget(row, 0)
        combo.setCurrentIndex(max(0, combo.findData(source)))

    _on_main(choose)
    time.sleep(0.6)
    for i in range(1, len(name) + 1):
        _on_main(lambda i=i: dlg.accounts.table.item(row, 1).setText(name[:i]))
        time.sleep(0.11)
    if role != "me":  # "Whose games": another player's
        time.sleep(0.5)

        def whose() -> None:
            combo = dlg.accounts.table.cellWidget(row, 2)
            combo.setCurrentIndex(max(0, combo.findData(role)))

        _on_main(whose)
    return "ok"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/do":
            if q.get("op") == "code":
                body = _type_code(q["text"])
            elif q.get("op") == "engine":
                body = _set_engine(int(q["threads"]), int(q["hash"]))
            elif q.get("op") == "account":
                body = _type_account(int(q["row"]), q["source"], q["name"], q.get("role", "me"))
            else:
                body = _on_main(lambda: _guarded(q.get("op", ""), q)) or "failed"
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body.encode())
            return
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


def _hide_from_addons_list() -> None:
    """Keep this test-only add-on out of Tools > Add-ons, so the install video shows only what a user would have."""
    from aqt.addons import AddonManager

    real = AddonManager.allAddons
    AddonManager.allAddons = lambda self: [a for a in real(self) if a != "kr_shots"]  # type: ignore[method-assign]


_hide_from_addons_list()
gui_hooks.profile_did_open.append(_start)
