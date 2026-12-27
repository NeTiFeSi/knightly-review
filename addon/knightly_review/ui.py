"""Qt dialogs: settings, engine finder/installer, and progress."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import ClassVar

from aqt import mw
from aqt.qt import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDesktopServices,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFontDatabase,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTimer,
    QUrl,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import showWarning, tooltip

from . import order, settings
from .runner import updater
from .statistics import open_statistics
from .vendor.knightly.engine import discover as kd
from .vendor.knightly.engine import install as ki
from .vendor.knightly.engine import maia as kmaia
from .vendor.knightly.options import DEFAULT_PGN_DIR
from .vendor.knightly.sources import lichess as kl
from .vendor.knightly.sources.lichess_login import LoginFlow

log = logging.getLogger(__name__)


def _bg(work, done, fail=None) -> None:
    """Run `work()` in a thread, then `done(result)` or `fail(exc)` on the main thread."""

    def run():
        try:
            r = work()
        except Exception as e:
            log.exception("background task failed")
            err = e  # `e` is unbound once the except block ends; the callback runs later
            mw.taskman.run_on_main(lambda: (fail or (lambda x: showWarning(str(x))))(err))
            return
        mw.taskman.run_on_main(lambda: done(r))

    threading.Thread(target=run, daemon=True).start()


def _copy(text: str) -> None:
    clipboard = QApplication.clipboard()
    assert clipboard is not None
    clipboard.setText(text)
    tooltip("Copied")


def _button(label: str, do: Callable[[], object]) -> QPushButton:
    button = QPushButton(label)
    button.clicked.connect(lambda: do())
    return button


def _row(*widgets: QWidget | None, wide: QWidget | None = None) -> QHBoxLayout:
    """Side by side. None: the free space; `wide`: the one of them that takes it instead."""
    row = QHBoxLayout()
    for widget in widgets:
        if widget is None:
            row.addStretch()
        else:
            row.addWidget(widget, int(widget is wide))
    return row


def _number(low: int, high: int, value: int, *, suffix: str = "", lowest: str = "") -> QSpinBox:
    """`lowest`: what to show for `low`."""
    box = QSpinBox()
    box.setRange(low, high)
    box.setSuffix(suffix)
    box.setSpecialValueText(lowest)
    box.setValue(value)
    return box


def _check(label: str, on: bool) -> QCheckBox:
    box = QCheckBox(label)
    box.setChecked(on)
    return box


def _wrapped(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


# ---------------------------------------------------------------- engine dialog


class EngineDialog(QDialog):
    """Find Stockfish, or help install it. `self.path` is the choice after accept()."""

    def __init__(self, parent: QWidget, current: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Knightly Review – Stockfish")
        self.path = current
        self.cancel = threading.Event()
        lay = QVBoxLayout(self)
        lay.addWidget(_wrapped("Knightly Review analyses your games with Stockfish on this computer."))

        self.found = QComboBox()
        self.status = _wrapped("Looking…")
        found_box = QGroupBox("Stockfish found on this computer")
        fl = QVBoxLayout(found_box)
        fl.addWidget(self.found)
        fl.addWidget(self.status)
        fl.addLayout(_row(_button("Check again", self.scan), _button("Choose a file…", self.browse), None))
        lay.addWidget(found_box)
        get_box = QGroupBox("Don't have it? Get Stockfish")
        gl = QVBoxLayout(get_box)
        self.options = ki.package_options()
        if self.options:
            opt = self.options[0]
            gl.addWidget(QLabel(f"Install it yourself with {opt.manager}, then press “Check again”:"))
            cmd = QLineEdit(opt.command)
            cmd.setReadOnly(True)
            copy = _button("Copy", lambda: _copy(opt.command))
            cmd_row = _row(cmd, copy)
            if opt.argv:
                run = _button("Run it for me", lambda: self.run_option(opt, run))
                cmd_row.addWidget(run)
            gl.addLayout(cmd_row)
            gl.addWidget(QLabel("Or:"))
        self.dl = _button("Download Stockfish for me (official build, about 100 MB)", self.download)
        gl.addWidget(self.dl)
        self.bar = QProgressBar()
        self.bar.hide()
        gl.addWidget(self.bar)
        where = _wrapped(f"Downloads go to {settings.ENGINES_DIR} and need no admin rights.")
        where.setStyleSheet("color: gray")
        gl.addWidget(where)
        lay.addWidget(get_box)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.found.currentIndexChanged.connect(self._pick)
        self.resize(560, 0)
        self.scan()

    def _pick(self) -> None:
        p = self.found.currentData()
        if p:
            self.path = p

    def scan(self, select: str = "") -> None:
        self.status.setText("Looking…")
        current = select or self.path

        def done(found: list[kd.EngineInfo]) -> None:
            self.found.clear()
            for e in found:
                self.found.addItem(f"{e.name}  ({e.found_in}: {e.path})", e.path)
            if not found:
                self.status.setText("Not found. Install Stockfish, or choose its file.")
                return
            self.status.setText(f"{len(found)} found.")
            idx = next((i for i, e in enumerate(found) if e.path == current), 0)
            self.found.setCurrentIndex(idx)
            self.path = found[idx].path

        _bg(lambda: kd.discover(str(settings.ENGINES_DIR), self.path or None), done)

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose the Stockfish program")
        if not path:
            return
        d = kd.probe_details(path)
        if not d:
            showWarning("That file doesn't answer as a UCI chess engine.", parent=self)
            return
        if not kd.is_stockfish(d):
            showWarning(f"That is {d}, not Stockfish. Knightly Review supports Stockfish only.", parent=self)
            return
        self.path = path
        self.scan(select=path)

    def run_option(self, opt: ki.InstallOption, button: QPushButton) -> None:
        button.setEnabled(False)
        self.status.setText(f"Running “{opt.command}”… this can take a few minutes.")

        def done(r):
            ok, out = r
            button.setEnabled(True)
            if not ok:
                showWarning(f"{opt.manager} failed:\n{out}", parent=self)
            self.scan()

        _bg(lambda: ki.run_option(opt), done)

    def download(self) -> None:
        self.dl.setEnabled(False)
        self.bar.show()
        self.bar.setRange(0, 0)

        def progress(done: int, total: int) -> None:
            def upd():
                if total:
                    self.bar.setRange(0, total)
                    self.bar.setValue(done)

            mw.taskman.run_on_main(upd)

        def ok(path: str) -> None:
            self.bar.hide()
            self.dl.setEnabled(True)
            tooltip("Stockfish is ready")
            self.path = path
            self.scan(select=path)

        def fail(e: Exception) -> None:
            self.bar.hide()
            self.dl.setEnabled(True)
            showWarning(f"Download failed:\n{e}", parent=self)

        _bg(lambda: ki.download_stockfish(str(settings.ENGINES_DIR), progress=progress, cancel=self.cancel), ok, fail)

    def reject(self) -> None:
        self.cancel.set()
        super().reject()


# ---------------------------------------------------------------- settings dialog


TIME_CLASSES = [
    ("ultraBullet", "UltraBullet"),
    ("bullet", "Bullet"),
    ("blitz", "Blitz"),
    ("rapid", "Rapid"),
    ("classical", "Classical"),
    ("correspondence", "Correspondence / daily"),
]


class AccountsTable(QWidget):
    """You, on each source: site and name."""

    SOURCES: ClassVar = [("lichess", "Lichess"), ("chesscom", "Chess.com"), ("pgn", "Name in PGN files")]

    def __init__(self, accounts: list[dict]):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Site", "Your username"])
        header, rows = self.table.horizontalHeader(), self.table.verticalHeader()
        assert header is not None  # one without rows is false
        assert rows is not None
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        rows.setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setToolTip(
            "A name in PGN files is matched against the White and\n"
            "Black headers, as the files write it (for example “Carlsen, Magnus”)."
        )
        self.table.setMinimumHeight(110)
        lay.addWidget(self.table)
        lay.addLayout(_row(_button("Add", self.add_row), _button("Remove", self.remove_selected), None))
        for a in accounts:
            self.add_row(a.get("source", "lichess"), a.get("name", ""))
        if not accounts:
            self.add_row("lichess")
            self.add_row("chesscom")

    def add_row(self, source: str = "lichess", name: str = "") -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        site = QComboBox()
        for data, label in self.SOURCES:
            site.addItem(label, data)
        site.setCurrentIndex(max(0, site.findData(source)))
        self.table.setCellWidget(r, 0, site)
        self.table.setItem(r, 1, QTableWidgetItem(name))

    def remove_selected(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)

    def _site(self, row: int) -> str:
        box = self.table.cellWidget(row, 0)
        assert isinstance(box, QComboBox)
        return box.currentData()

    def accounts(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 1)
            name = item.text().strip() if item else ""
            if name:
                out.append({"source": self._site(r), "name": name})
        return out

    def add_if_missing(self, source: str, name: str) -> None:
        """After a Lichess login: the account becomes yours, in an empty row of that site or a new one."""
        if not name or any(a["source"] == source and a["name"].lower() == name.lower() for a in self.accounts()):
            return
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 1)
            if self._site(r) == source and not (item and item.text().strip()):
                self.table.setItem(r, 1, QTableWidgetItem(name))
                return
        self.add_row(source, name)


class PathList(QWidget):
    """PGN files and folders (searched for *.pgn) to read games from."""

    def __init__(self, paths: list[str]):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.addItems(paths)
        self.list.setMaximumHeight(70)
        lay.addWidget(self.list, 1)
        col = QVBoxLayout()
        for label, fn in (("Add file…", self.add_file), ("Add folder…", self.add_folder), ("Remove", self.remove)):
            col.addWidget(_button(label, fn))
        col.addStretch()
        lay.addLayout(col)

    def add_file(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "PGN files", "", "PGN (*.pgn *.PGN);;All files (*)")
        self.list.addItems([f for f in files if f not in self.paths()])

    def add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "A folder with PGN files")
        if d and d not in self.paths():
            self.list.addItem(d)

    def remove(self) -> None:
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))

    def paths(self) -> list[str]:
        return [item.text() for i in range(self.list.count()) if (item := self.list.item(i)) is not None]


SAVE_CHANGES = (("ask", "Ask whether to save them"), ("always", "Save them"), ("never", "Don't save them"))


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("Knightly Review – settings")
        self.cfg = settings.load()
        self.login: LoginFlow | None = None
        self.cancel = threading.Event()
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        f = QFormLayout(inner)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        self.accounts = AccountsTable(self.cfg["accounts"])
        f.addRow(self.accounts)
        self.login_status = _wrapped()
        self.login_btn = _button("", self.toggle_login)
        f.addRow("Lichess login:", _row(self.login_status, self.login_btn, wide=self.login_status))
        self.pgn = PathList(self.cfg["pgn_paths"])
        f.addRow("PGN files with your games:", self.pgn)

        self.pgn_dir = QLineEdit(self.cfg["pgn_dir"])
        self.pgn_dir.setPlaceholderText(DEFAULT_PGN_DIR)
        choose = _button("Choose…", self.pick_pgn_dir)
        f.addRow("Annotated games go to:", _row(self.pgn_dir, choose, wide=self.pgn_dir))
        self.deck = QLineEdit(self.cfg["deck"])
        f.addRow("Deck:", self.deck)
        ordered = mw.col is None or order.wanted(mw.col)
        self.order = _check("Most useful mistakes first, at most one per game a day", ordered)
        self.order.setToolTip(
            "First the mistakes that cost you much, that players at your rating can avoid, that you repeat, and that are "
            "recent.\nThe deck gets an options preset of its own. Reviews and other decks stay as they are.\n"
            "Study the deck itself: a deck above it has its own order."
        )
        f.addRow("New cards:", self.order)
        self.save_changes = QComboBox()
        for value, label in SAVE_CHANGES:
            self.save_changes.addItem(label, value)
        self.save_changes.setCurrentIndex(max(0, self.save_changes.findData(self.cfg.get("save_changes"))))
        self.save_changes.setToolTip("The moves and comments you add to a game on the back of its card.")
        f.addRow("Leaving a card with unsaved changes:", self.save_changes)

        self.days = _number(0, 36500, int(self.cfg["history_days"]), suffix=" days", lowest="all time")
        f.addRow("Look back:", self.days)
        chosen = set(self.cfg["time_classes"] or [])
        self.time_classes: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        for i, (tc, label) in enumerate(TIME_CLASSES):
            self.time_classes[tc] = _check(label, not chosen or tc in chosen)
            grid.addWidget(self.time_classes[tc], i // 3, i % 3)
        f.addRow("Time controls:", grid)
        self.rated_only = _check("Rated games only", bool(self.cfg["rated_only"]))
        f.addRow("", self.rated_only)
        self.on_start = _check("When Anki starts", bool(self.cfg["update_on_startup"]))
        hours = int(self.cfg["update_every_hours"])
        self.every = _number(0, 168, hours, suffix=" h", lowest="and when you ask (Update now)")
        self.every.setPrefix("and every ")
        f.addRow("Fetch new games:", _row(self.on_start, self.every))
        self.contact = QLineEdit(self.cfg["contact_email"])
        self.contact.setPlaceholderText("optional")
        self.contact.setToolTip(
            "Chess.com asks programs that use its API for a way to contact whoever runs them.\n"
            "If you enter an email address, it is sent to Chess.com with each download, and nowhere else."
        )
        f.addRow("Email for Chess.com:", self.contact)

        self.engine_path = self.cfg["stockfish_path"]
        self.engine = _wrapped()
        f.addRow("Stockfish:", _row(self.engine, _button("Change…", self.pick_engine), wide=self.engine))
        self.maia_model = str(self.cfg["maia_model"])
        self.maia_status = _wrapped()
        self.maia_dl = _button("Download (66 MB)", self.download_maia)
        f.addRow("Maia-3:", _row(self.maia_status, self.maia_dl, wide=self.maia_status))
        self.search_depth = _number(6, 40, int(self.cfg["depth"]))
        f.addRow("Search depth:", self.search_depth)
        self.threads = _number(0, 256, int(self.cfg["threads"]), lowest="all CPU cores but one")
        f.addRow("Stockfish threads:", self.threads)
        self.hash = _number(16, 65536, int(self.cfg["hash_mb"]), suffix=" MB")
        self.hash.setSingleStep(64)
        f.addRow("Stockfish hash (RAM):", self.hash)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        self.resize(680, 720)
        self._show_engine()
        self._show_maia()
        self._show_login()
        if not self.engine_path:  # pick a found Stockfish silently if there is one
            _bg(lambda: kd.discover(str(settings.ENGINES_DIR)), self._auto_engines, lambda e: None)

    def _auto_engines(self, found) -> None:
        if found and not self.engine_path:
            self.engine_path = found[0].path
            self._show_engine()

    def _show_engine(self) -> None:
        self.engine.setText(self.engine_path or "<b>Not found.</b> Press “Change…” to find or install Stockfish.")

    def pick_engine(self) -> None:
        d = EngineDialog(self, self.engine_path)
        if d.exec() and d.path:
            self.engine_path = d.path
            self._show_engine()

    def pick_pgn_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Annotated games go to", self.pgn_dir.text())
        if d:
            self.pgn_dir.setText(d)

    def _show_maia(self, busy: str = "") -> None:
        if busy:
            text = busy
        elif self.maia_model:
            text = "Installed."
        else:
            text = "Not installed. It gives the moves players of each rating make; the annotations need it."
        self.maia_status.setText(text)
        self.maia_dl.setEnabled(not busy)

    def download_maia(self) -> None:
        def progress(what: str, done: int, total: int) -> None:
            pct = f" {100 * done // total}%" if total else ""
            mw.taskman.run_on_main(lambda: self._show_maia(f"Downloading {what}…{pct}"))

        def ok(path: str) -> None:
            self.maia_model = path
            self._show_maia()

        def fail(e: Exception) -> None:
            self._show_maia()
            if not self.cancel.is_set():
                showWarning(f"Maia-3 could not be installed:\n{e}", parent=self)

        self._show_maia("Downloading…")
        dest = str(settings.MAIA_DIR)
        _bg(lambda: kmaia.download(dest, progress=progress, cancel=self.cancel), ok, fail)

    def _show_login(self) -> None:
        sec = settings.secrets()
        if sec.get("lichess_token"):
            self.login_btn.setText("Log out")
            self.login_status.setText(f"Logged in as {sec.get('lichess_login', '?')} (faster downloads).")
        else:
            self.login_btn.setText("Log in…")
            self.login_status.setText("Optional: logging in makes downloads faster.")

    def toggle_login(self) -> None:
        sec = settings.secrets()
        if sec.get("lichess_token"):
            sec.pop("lichess_token", None)
            sec.pop("lichess_login", None)
            settings.save_secrets(sec)
            self._show_login()
            return
        flow = LoginFlow()
        self.login = flow
        url = flow.start()
        QDesktopServices.openUrl(QUrl(url))
        self.login_btn.setEnabled(False)
        self.login_status.setText("Waiting for you to approve in the browser…")

        def work():
            token = flow.wait(timeout=300)
            return token, kl.account(token).get("username", "")

        def done(r):
            token, name = r
            sec = settings.secrets()
            sec.update(lichess_token=token, lichess_login=name)
            settings.save_secrets(sec)
            self.accounts.add_if_missing("lichess", name)
            self.login_btn.setEnabled(True)
            self._show_login()

        def fail(e):
            self.login_btn.setEnabled(True)
            self._show_login()
            showWarning(f"Lichess login failed: {e}", parent=self)

        _bg(work, done, fail)

    def save(self) -> None:
        accounts = self.accounts.accounts()
        classes = [tc for tc, box in self.time_classes.items() if box.isChecked()]
        problem = (
            "Add your Lichess or Chess.com username, or your name in your PGN files."
            if not accounts
            else "Choose Stockfish first."
            if not self.engine_path
            else "Download Maia-3 first."
            if not self.maia_model
            else "Choose at least one time control."
            if not classes
            else ""
        )
        if problem:
            showWarning(problem, parent=self)
            return
        settings.save(
            {
                "accounts": accounts,
                "pgn_paths": self.pgn.paths(),
                "pgn_dir": self.pgn_dir.text().strip(),
                "contact_email": self.contact.text().strip(),
                "stockfish_path": self.engine_path,
                "maia_model": self.maia_model,
                "depth": self.search_depth.value(),
                "threads": self.threads.value(),
                "hash_mb": self.hash.value(),
                "history_days": self.days.value(),
                "time_classes": classes,
                "rated_only": self.rated_only.isChecked(),
                "deck": self.deck.text().strip() or "Knightly Review",
                "update_on_startup": self.on_start.isChecked(),
                "update_every_hours": self.every.value(),
                "save_changes": self.save_changes.currentData(),
                "setup_done": True,
            }
        )
        if mw.col is not None:
            order.choose(mw.col, self.order.isChecked())
        updater.schedule()
        updater.sync()
        self.accept()
        start_update()

    def reject(self) -> None:
        self.cancel.set()
        if self.login:
            self.login.close()
        if not self.cfg.get("setup_done"):
            settings.save({**settings.load(), "setup_done": True})  # don't nag on every start
        super().reject()


# ---------------------------------------------------------------- progress window


class ProgressWindow(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("Knightly Review – progress")
        lay = QVBoxLayout(self)
        self.label = _wrapped()
        lay.addWidget(self.label)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        lay.addWidget(self.bar)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        lay.addWidget(self.log, 1)
        self._seq = 0
        update = _button("Update now", lambda: updater.start(manual=True))
        self.cancel_btn = _button("Cancel", updater.stop)
        lay.addLayout(_row(update, self.cancel_btn, None, _button("Hide (keeps running)", self.hide)))
        self.resize(620, 420)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(300)
        self._poll()

    def _poll(self) -> None:
        self.label.setText(updater.message)
        self.bar.setVisible(updater.running)
        self.cancel_btn.setEnabled(updater.running)
        for seq, line in updater.history_since(self._seq):
            self.log.appendPlainText(line)
            self._seq = seq


_progress: ProgressWindow | None = None


def show_progress() -> None:
    global _progress
    if _progress is None:
        _progress = ProgressWindow(mw)
    _progress.show()
    _progress.raise_()
    _progress.activateWindow()


def start_update() -> None:
    if updater.running or updater.start(manual=True):
        show_progress()


def open_settings() -> None:
    SettingsDialog(mw).exec()


def setup_menu() -> None:
    menu = mw.form.menuTools.addMenu("Knightly Review")
    for label, fn in (
        ("Update now", start_update),
        ("Show progress", show_progress),
        ("Statistics", open_statistics),
        ("Settings…", open_settings),
    ):
        a = menu.addAction(label)
        a.triggered.connect(lambda _=False, f=fn: f())
    mw.addonManager.setConfigAction(settings.ADDON, open_settings)
