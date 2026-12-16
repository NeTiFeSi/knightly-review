"""Qt dialogs: settings, engine finder/installer, and progress."""

from __future__ import annotations

import logging
import threading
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

from . import mobile, settings
from .runner import updater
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


# ---------------------------------------------------------------- engine dialog


class EngineDialog(QDialog):
    """Find Stockfish, or help install it. `self.path` is the choice after accept()."""

    def __init__(self, parent: QWidget, current: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Knightly Review – Stockfish")
        self.path = current
        self.cancel = threading.Event()
        lay = QVBoxLayout(self)
        intro = QLabel("Knightly Review analyses your games with Stockfish on this computer.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.found = QComboBox()
        self.status = QLabel("Looking…")
        self.status.setWordWrap(True)
        found_box = QGroupBox("Stockfish found on this computer")
        fl = QVBoxLayout(found_box)
        fl.addWidget(self.found)
        fl.addWidget(self.status)
        row = QHBoxLayout()
        recheck = QPushButton("Check again")
        recheck.clicked.connect(self.scan)
        browse = QPushButton("Choose a file…")
        browse.clicked.connect(self.browse)
        row.addWidget(recheck)
        row.addWidget(browse)
        row.addStretch()
        fl.addLayout(row)
        lay.addWidget(found_box)
        get_box = QGroupBox("Don't have it? Get Stockfish")
        gl = QVBoxLayout(get_box)
        self.options = ki.package_options()
        if self.options:
            opt = self.options[0]
            gl.addWidget(QLabel(f"Install it yourself with {opt.manager}, then press “Check again”:"))
            cmd_row = QHBoxLayout()
            cmd = QLineEdit(opt.command)
            cmd.setReadOnly(True)
            copy = QPushButton("Copy")
            copy.clicked.connect(lambda: (QApplication.clipboard().setText(opt.command), tooltip("Copied")))
            cmd_row.addWidget(cmd)
            cmd_row.addWidget(copy)
            if opt.argv:
                run = QPushButton("Run it for me")
                run.clicked.connect(lambda: self.run_option(opt, run))
                cmd_row.addWidget(run)
            gl.addLayout(cmd_row)
            gl.addWidget(QLabel("Or:"))
        self.dl = QPushButton("Download Stockfish for me (official build, about 100 MB)")
        self.dl.clicked.connect(self.download)
        gl.addWidget(self.dl)
        self.bar = QProgressBar()
        self.bar.hide()
        gl.addWidget(self.bar)
        where = QLabel(f"Downloads go to {settings.ENGINES_DIR} and need no admin rights.")
        where.setWordWrap(True)
        where.setStyleSheet("color: gray")
        gl.addWidget(where)
        lay.addWidget(get_box)
        self._buttons(lay)

    def _buttons(self, lay: QVBoxLayout) -> None:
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
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setToolTip(
            "A name in PGN files is matched against the White and\n"
            "Black headers, as the files write it (for example “Carlsen, Magnus”)."
        )
        self.table.setMinimumHeight(110)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        add = QPushButton("Add")
        add.clicked.connect(lambda: self.add_row())
        remove = QPushButton("Remove")
        remove.clicked.connect(self.remove_selected)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch()
        lay.addLayout(row)
        for a in accounts:
            self.add_row(a.get("source", "lichess"), a.get("name", ""))
        if not accounts:
            self.add_row("lichess")
            self.add_row("chesscom")

    def _combo(self, items, value: str) -> QComboBox:
        c = QComboBox()
        for data, label in items:
            c.addItem(label, data)
        c.setCurrentIndex(max(0, c.findData(value)))
        return c

    def add_row(self, source: str = "lichess", name: str = "") -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setCellWidget(r, 0, self._combo(self.SOURCES, source))
        self.table.setItem(r, 1, QTableWidgetItem(name))

    def remove_selected(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)

    def accounts(self) -> list[dict]:
        out = []
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 1)
            name = item.text().strip() if item else ""
            if name:
                out.append(
                    {
                        "source": self.table.cellWidget(r, 0).currentData(),
                        "name": name,
                    }
                )
        return out

    def add_if_missing(self, source: str, name: str) -> None:
        """After a Lichess login: the account becomes yours, in an empty row of that site or a new one."""
        if not name or any(a["source"] == source and a["name"].lower() == name.lower() for a in self.accounts()):
            return
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 1)
            if self.table.cellWidget(r, 0).currentData() == source and not (item and item.text().strip()):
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
            b = QPushButton(label)
            b.clicked.connect(fn)
            col.addWidget(b)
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
        return [self.list.item(i).text() for i in range(self.list.count())]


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

        self.accounts = AccountsTable(self.cfg.get("accounts", []))
        f.addRow(self.accounts)
        self.login_btn = QPushButton()
        self.login_status = QLabel()
        self.login_status.setWordWrap(True)
        self.login_btn.clicked.connect(self.toggle_login)
        row = QHBoxLayout()
        row.addWidget(self.login_status, 1)
        row.addWidget(self.login_btn)
        f.addRow("Lichess login:", row)
        self.pgn = PathList(self.cfg.get("pgn_paths", []))
        f.addRow("PGN files with your games:", self.pgn)

        self.pgn_dir = QLineEdit(self.cfg.get("pgn_dir", ""))
        self.pgn_dir.setPlaceholderText(DEFAULT_PGN_DIR)
        choose = QPushButton("Choose…")
        choose.clicked.connect(self.pick_pgn_dir)
        row = QHBoxLayout()
        row.addWidget(self.pgn_dir, 1)
        row.addWidget(choose)
        f.addRow("Annotated games go to:", row)
        self.deck = QLineEdit(self.cfg.get("deck", "Knightly Review"))
        f.addRow("Deck:", self.deck)

        self.days = QSpinBox()
        self.days.setRange(0, 36500)
        self.days.setSuffix(" days")
        self.days.setSpecialValueText("all time")
        self.days.setValue(max(0, int(self.cfg.get("history_days", 0))))
        f.addRow("Look back:", self.days)
        chosen = set(self.cfg.get("time_classes") or [])
        self.time_classes: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        for i, (tc, label) in enumerate(TIME_CLASSES):
            box = QCheckBox(label)
            box.setChecked(not chosen or tc in chosen)
            self.time_classes[tc] = box
            grid.addWidget(box, i // 3, i % 3)
        f.addRow("Time controls:", grid)
        self.rated_only = QCheckBox("Rated games only")
        self.rated_only.setChecked(bool(self.cfg.get("rated_only", False)))
        f.addRow("", self.rated_only)
        self.on_start = QCheckBox("When Anki starts")
        self.on_start.setChecked(bool(self.cfg.get("update_on_startup", True)))
        self.every = QSpinBox()
        self.every.setRange(0, 168)
        self.every.setSuffix(" h")
        self.every.setPrefix("and every ")
        self.every.setSpecialValueText("and when you ask (Update now)")
        self.every.setValue(int(self.cfg.get("update_every_hours", 6)))
        row = QHBoxLayout()
        row.addWidget(self.on_start)
        row.addWidget(self.every)
        f.addRow("Fetch new games:", row)
        self.contact = QLineEdit(self.cfg.get("contact_email", ""))
        self.contact.setPlaceholderText("optional")
        self.contact.setToolTip(
            "Chess.com asks programs that use its API for a way to contact whoever runs them.\n"
            "If you enter an email address, it is sent to Chess.com with each download, and nowhere else."
        )
        f.addRow("Email for Chess.com:", self.contact)

        self.engine_path = self.cfg.get("stockfish_path", "")
        self.engine = QLabel()
        self.engine.setWordWrap(True)
        change = QPushButton("Change…")
        change.clicked.connect(self.pick_engine)
        row = QHBoxLayout()
        row.addWidget(self.engine, 1)
        row.addWidget(change)
        f.addRow("Stockfish:", row)
        self.maia_model = str(self.cfg.get("maia_model", ""))
        self.maia_status = QLabel()
        self.maia_status.setWordWrap(True)
        self.maia_dl = QPushButton("Download (66 MB)")
        self.maia_dl.clicked.connect(self.download_maia)
        row = QHBoxLayout()
        row.addWidget(self.maia_status, 1)
        row.addWidget(self.maia_dl)
        f.addRow("Maia-3:", row)
        self.depth = QSpinBox()
        self.depth.setRange(6, 40)
        self.depth.setValue(int(self.cfg.get("depth", 12)))
        f.addRow("Search depth:", self.depth)
        self.threads = QSpinBox()
        self.threads.setRange(0, 256)
        self.threads.setSpecialValueText("all CPU cores but one")
        self.threads.setValue(int(self.cfg.get("threads", 0)))
        f.addRow("Stockfish threads:", self.threads)
        self.hash = QSpinBox()
        self.hash.setRange(16, 65536)
        self.hash.setSingleStep(64)
        self.hash.setSuffix(" MB")
        self.hash.setValue(int(self.cfg.get("hash_mb", 256)))
        f.addRow("Stockfish hash (RAM):", self.hash)
        self.phones = QCheckBox("Stockfish and Maia-3 on AnkiDroid (39 MB in your collection's media)")
        self.phones.setChecked(bool(self.cfg.get("mobile_engines")))
        f.addRow("Phones:", self.phones)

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
                "depth": self.depth.value(),
                "threads": self.threads.value(),
                "hash_mb": self.hash.value(),
                "mobile_engines": self.phones.isChecked(),
                "history_days": self.days.value(),
                "time_classes": classes,
                "rated_only": self.rated_only.isChecked(),
                "deck": self.deck.text().strip() or "Knightly Review",
                "update_on_startup": self.on_start.isChecked(),
                "update_every_hours": self.every.value(),
                "setup_done": True,
            }
        )
        updater.schedule()
        updater.sync()
        if self.phones.isChecked() and not mobile.downloaded(settings.MOBILE_DIR):
            _fetch_mobile(self.maia_model)
        self.accept()
        start_update()

    def reject(self) -> None:
        self.cancel.set()
        if self.login:
            self.login.close()
        if not self.cfg.get("setup_done"):
            settings.save({**settings.load(), "setup_done": True})  # don't nag on every start
        super().reject()


def _fetch_mobile(maia_model: str) -> None:
    def done(_result: None) -> None:
        tooltip("Knightly Review: Stockfish and Maia-3 for your phone are ready. Sync to send them.", period=6000)
        updater.sync()

    def fail(e: Exception) -> None:
        showWarning(f"Stockfish and Maia-3 for your phone could not be downloaded:\n{e}")

    tooltip("Knightly Review: downloading Stockfish and Maia-3 for your phone…")
    _bg(lambda: mobile.download(settings.MOBILE_DIR, maia_model), done, fail)


# ---------------------------------------------------------------- progress window


class ProgressWindow(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("Knightly Review – progress")
        lay = QVBoxLayout(self)
        self.label = QLabel()
        self.label.setWordWrap(True)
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
        row = QHBoxLayout()
        update = QPushButton("Update now")
        update.clicked.connect(lambda: updater.start(manual=True))
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(lambda: updater.stop())
        hide = QPushButton("Hide (keeps running)")
        hide.clicked.connect(self.hide)
        row.addWidget(update)
        row.addWidget(self.cancel_btn)
        row.addStretch()
        row.addWidget(hide)
        lay.addLayout(row)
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
        ("Settings…", open_settings),
    ):
        a = menu.addAction(label)
        a.triggered.connect(lambda _=False, f=fn: f())
    mw.addonManager.setConfigAction(settings.ADDON, open_settings)
