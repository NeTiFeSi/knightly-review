"""Qt dialogs: settings (first-run setup), engine finder/installer, and update progress."""

from __future__ import annotations

import logging
import threading
import time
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
    QDoubleSpinBox,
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
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    Qt,
    QTableWidget,
    QTableWidgetItem,
    QTimer,
    QUrl,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import askUser, showWarning, tooltip

from . import collection, settings
from .runner import LABELS as LABELS_SHORT
from .runner import updater
from .vendor.knightly import newcards as knewcards
from .vendor.knightly import profiles as kprofiles
from .vendor.knightly import ratings as kratings
from .vendor.knightly.cache import SqliteCache
from .vendor.knightly.engine import discover as kd
from .vendor.knightly.engine import install as ki
from .vendor.knightly.engine import maia as kmaia
from .vendor.knightly.export import export_all
from .vendor.knightly.sources import lichess as kl
from .vendor.knightly.sources.lichess_login import LoginFlow
from .vendor.knightly.stages import extract as kextract

log = logging.getLogger(__name__)


def _number(value, default: float) -> float:
    """A setting read as a number: the default when a hand-edited config holds something else."""
    try:
        return float(value if value is not None else default)
    except (TypeError, ValueError):
        return default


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
        if not kd.is_stockfish(d[0]):
            showWarning(f"That is {d[0]}, not Stockfish. Knightly Review supports Stockfish only.", parent=self)
            return
        if not d[1]:
            showWarning(
                f"{d[0]} doesn't report win/draw/loss (the UCI_ShowWDL option), which Knightly "
                "Review needs to judge moves. Please update it.",
                parent=self,
            )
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
    """The accounts whose games are collected: site, name, and whether they are yours or another player's."""

    SOURCES: ClassVar = [("lichess", "Lichess"), ("chesscom", "Chess.com"), ("pgn", "Name in PGN files")]
    ROLES: ClassVar = [("me", "Mine"), ("other", "Another player")]

    def __init__(self, accounts: list[dict]):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Site", "Username", "Whose games"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setToolTip(
            "Puzzles are made from your games. Other players' games (masters, rivals, players to compare\n"
            "with) are downloaded and exported too. A name in PGN files is matched against the White and\n"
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
            self.add_row(a.get("source", "lichess"), a.get("name", ""), a.get("role", "me"))
        if not accounts:
            self.add_row("lichess")
            self.add_row("chesscom")

    def _combo(self, items, value: str) -> QComboBox:
        c = QComboBox()
        for data, label in items:
            c.addItem(label, data)
        c.setCurrentIndex(max(0, c.findData(value)))
        return c

    def add_row(self, source: str = "lichess", name: str = "", role: str = "me") -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setCellWidget(r, 0, self._combo(self.SOURCES, source))
        self.table.setItem(r, 1, QTableWidgetItem(name))
        self.table.setCellWidget(r, 2, self._combo(self.ROLES, role))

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
                        "role": self.table.cellWidget(r, 2).currentData(),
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
    def __init__(self, parent: QWidget, first_run: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Knightly Review – settings")
        self.cfg = settings.load()
        self.login: LoginFlow | None = None
        self.first_run = first_run
        lay = QVBoxLayout(self)
        if first_run:
            hello = QLabel(
                "<b>Welcome to Knightly Review.</b> Add your accounts on the Games page and check that Stockfish "
                "was found on the Engine page. New cards will be made from your recent games, and kept up to "
                "date in the background."
            )
            hello.setWordWrap(True)
            lay.addWidget(hello)
            # #98: a starting profile (you can change every setting later; Serious is the defaults)
            self.start_with = QComboBox()
            for name, about in (
                (kprofiles.CASUAL, "few cards, graded for you, with hints"),
                (kprofiles.SERIOUS, "the defaults"),
                (kprofiles.COACH, "many cards, the clock and the evaluation shown"),
            ):
                self.start_with.addItem(f"{name}: {about}", name)
            self.start_with.setCurrentIndex(1)
            row = QHBoxLayout()
            row.addWidget(QLabel("Start with:"))
            row.addWidget(self.start_with, 1)
            lay.addLayout(row)
        self.profile_status = QLabel()  # #98: which starting profile the settings match, or Custom
        self.profile_status.setWordWrap(True)
        lay.addWidget(self.profile_status)
        body = QHBoxLayout()
        self.page_list = QListWidget()
        self.page_list.setMaximumWidth(150)
        self.pages = QStackedWidget()
        self.page_list.currentRowChanged.connect(self._show_page)
        body.addWidget(self.page_list)
        body.addWidget(self.pages, 1)
        lay.addLayout(body, 1)
        # the pages a player uses first, then the Advanced ones (#98)
        self._page_games()
        self._page_puzzles()
        self._header("Advanced")
        self._page_engine()
        self._page_annotate()
        self._page_candidates()
        self._page_study()
        self._page_notes()
        self.page_list.setCurrentRow(0)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(860, 600)
        self.engine_path = self.cfg.get("stockfish_path") or self.cfg.get("engine_path", "")
        self._show_profile()
        self._show_engine()
        self._show_login()
        if not self.engine_path:
            # Pick a found Stockfish silently if there is one.
            _bg(lambda: kd.discover(str(settings.ENGINES_DIR)), self._auto_engines, lambda e: None)

    def _show_profile(self) -> None:
        """The profile the settings as stored match (#98), or Custom when a profile's value was changed."""
        shipped = collection.shipped_card_settings() or {}
        card = (collection.card_settings(mw.col) if mw and mw.col else None) or shipped
        name = kprofiles.of(self.cfg, card, settings.defaults(), shipped)
        if name == kprofiles.CUSTOM:
            self.profile_status.setText(
                "Your settings: <b>Custom</b>. You changed some of the values a profile sets (Casual, Serious "
                "or Coach); the other values are yours too."
            )
        else:
            self.profile_status.setText(f"Your settings: <b>{name}</b>.")

    # --- pages: one per stage, plus the engine they share
    def _header(self, text: str) -> None:
        """A row of the page list that is only a heading (no page, can't be selected)."""
        item = QListWidgetItem(text)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        self.page_list.addItem(item)

    def _show_page(self, row: int) -> None:
        index = self.page_list.item(row).data(Qt.ItemDataRole.UserRole) if row >= 0 else None
        if index is not None:
            self.pages.setCurrentIndex(index)

    def _page(self, name: str, about: str) -> QFormLayout:
        """A page of the dialog: its title, what the stage does, and a form for its settings."""
        item = QListWidgetItem(name)
        item.setData(Qt.ItemDataRole.UserRole, self.pages.count())  # its stacked index (headings have none)
        self.page_list.addItem(item)
        inner = QWidget()
        col = QVBoxLayout(inner)
        title = QLabel(f"<h3>{name}</h3>")
        text = QLabel(about)
        text.setWordWrap(True)
        text.setStyleSheet("color: gray")
        col.addWidget(title)
        col.addWidget(text)
        form = QFormLayout()
        col.addLayout(form)
        col.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        self.pages.addWidget(scroll)
        return form

    def _go(self, name: str) -> None:
        for i in range(self.page_list.count()):
            if self.page_list.item(i).text() == name:
                self.page_list.setCurrentRow(i)

    @staticmethod
    def _minutes(value: float, none: str, tip: str) -> QSpinBox:
        w = QSpinBox()
        w.setRange(0, 24 * 60)
        w.setSuffix(" min")
        w.setSpecialValueText(none)
        w.setValue(int(value))
        w.setToolTip(tip)
        return w

    @staticmethod
    def _percent(value: float, low: float, high: float, tip: str) -> QDoubleSpinBox:
        w = QDoubleSpinBox()
        w.setRange(low, high)
        w.setSingleStep(0.5)
        w.setSuffix(" %")
        w.setValue(float(value))
        w.setToolTip(tip)
        return w

    def _page_games(self) -> None:
        f = self._page(
            "Games",
            "Whose games are collected and when. Puzzles are made from your games; other players' games "
            "(masters, rivals, players to compare with) are downloaded and exported too.",
        )
        self.accounts = AccountsTable(self.cfg.get("accounts", []))
        f.addRow(self.accounts)
        self.login_btn = QPushButton()
        self.login_status = QLabel()
        self.login_status.setWordWrap(True)
        self.login_btn.clicked.connect(self.toggle_login)
        lrow = QHBoxLayout()
        lrow.addWidget(self.login_status, 1)
        lrow.addWidget(self.login_btn)
        f.addRow("Lichess login:", lrow)
        self.pgn = PathList(self.cfg.get("pgn_paths", []))
        f.addRow("PGN files:", self.pgn)
        days = int(self.cfg.get("history_days", 90))
        self.days = QSpinBox()
        self.days.setRange(1, 36500)
        self.days.setValue(days if days > 0 else 90)
        self.days.setSuffix(" days")
        self.all_time = QCheckBox("All time")
        self.all_time.setToolTip(
            "Download every game you ever played. Analysis then carries on over several\n"
            "updates, the positions you reach most often first."
        )
        self.all_time.toggled.connect(lambda on: self.days.setEnabled(not on))
        self.all_time.setChecked(days <= 0)
        self.days.setEnabled(days > 0)
        drow = QHBoxLayout()
        drow.addWidget(self.days)
        drow.addWidget(self.all_time)
        drow.addStretch()
        f.addRow("Look back:", drow)
        chosen = set(self.cfg.get("time_classes") or [])
        self.time_classes: dict[str, QCheckBox] = {}
        tgrid = QGridLayout()
        for i, (tc, label) in enumerate(TIME_CLASSES):
            box = QCheckBox(label)
            box.setChecked(not chosen or tc in chosen)
            self.time_classes[tc] = box
            tgrid.addWidget(box, i // 3, i % 3)
        f.addRow("Time controls:", tgrid)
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
        srow = QHBoxLayout()
        srow.addWidget(self.on_start)
        srow.addWidget(self.every)
        srow.addStretch()
        f.addRow("Fetch new games:", srow)
        self.export_dir = QLineEdit(self.cfg.get("export_dir", ""))
        self.export_dir.setPlaceholderText("off")
        self.export_dir.setToolTip("After new games arrive, every account's games are written here as PGN files.")
        browse = QPushButton("Choose…")
        browse.clicked.connect(self.pick_export_dir)
        erow = QHBoxLayout()
        erow.addWidget(self.export_dir, 1)
        erow.addWidget(browse)
        f.addRow("Export games to:", erow)
        self.contact = QLineEdit(self.cfg.get("contact_email", ""))
        self.contact.setPlaceholderText("optional")
        self.contact.setToolTip(
            "Chess.com asks programs that use its API for a way to contact whoever runs them.\n"
            "If you enter an email address, it is sent to Chess.com with each download, and nowhere else."
        )
        f.addRow("Email for Chess.com:", self.contact)

    def _page_engine(self) -> None:
        f = self._page(
            "Engine",
            "Stockfish, shared by every stage: making cards comes first, annotating waits. It is stopped when "
            "idle for a minute.",
        )
        self.engine = QLabel()
        self.engine.setWordWrap(True)
        change = QPushButton("Change…")
        change.clicked.connect(self.pick_engine)
        row = QHBoxLayout()
        row.addWidget(self.engine, 1)
        row.addWidget(change)
        f.addRow("Stockfish:", row)
        self.threads = QSpinBox()
        self.threads.setRange(0, 256)
        self.threads.setSpecialValueText("half the CPU cores")
        self.threads.setValue(int(self.cfg.get("threads", 0)))
        f.addRow("Threads:", self.threads)
        self.hash = QSpinBox()
        self.hash.setRange(16, 65536)
        self.hash.setSingleStep(64)
        self.hash.setSuffix(" MB")
        self.hash.setValue(int(self.cfg.get("hash_mb", 64)))
        self.hash.setToolTip("Memory for Stockfish's hash table. More helps deeper searches.")
        f.addRow("Hash (RAM):", self.hash)
        self._maia_row(f)

    # --- Maia-3: optional, a model of the moves humans play at each rating
    def _maia_row(self, f: QFormLayout) -> None:
        self.maia_model = str(self.cfg.get("maia_model", ""))
        self.maia_python = str(self.cfg.get("maia_python", ""))
        self.maia_off_chosen = bool(self.cfg.get("maia_off", False))  # "Don't use": no looking for one either
        self.maia_cancel = threading.Event()
        self.maia_status = QLabel()
        self.maia_status.setWordWrap(True)
        self.maia_dl = QPushButton("Download (66 MB)")
        self.maia_dl.setToolTip(
            "The Maia-3 5M model (CSSLab) and the onnxruntime library it runs with, into the add-on's folder."
        )
        self.maia_dl.clicked.connect(self.download_maia)
        self.maia_py = QPushButton("Use a Python with maia3…")
        self.maia_py.setToolTip(
            "Advanced: a Python where the maia3 package (github.com/CSSLab/maia3, with torch) is installed. "
            "It can use a GPU."
        )
        self.maia_py.clicked.connect(self.pick_maia_python)
        self.maia_off = QPushButton("Don't use")
        self.maia_off.clicked.connect(self.maia_not_used)
        buttons = QHBoxLayout()
        for b in (self.maia_dl, self.maia_py, self.maia_off):
            buttons.addWidget(b)
        buttons.addStretch()
        box = QVBoxLayout()
        box.addWidget(self.maia_status)
        box.addLayout(buttons)
        f.addRow("Maia-3 (optional):", box)
        self._show_maia()
        if not (self.maia_python or self.maia_model or self.maia_off_chosen):
            # Use an installed one silently if there is one (the maia3 package, as for Stockfish on the PATH).
            _bg(kmaia.find_python, self._auto_maia, lambda e: None)

    def _auto_maia(self, python: str | None) -> None:
        if python and not (self.maia_python or self.maia_model or self.maia_off_chosen):
            self.maia_python = python
            self._show_maia()

    def _show_maia(self, busy: str = "") -> None:
        if busy:
            text = busy
        elif self.maia_python:
            text = f"Maia-3 runs in {self.maia_python} (the maia3 package)."
        elif self.maia_model:
            text = "Maia-3 (5M) is installed."
        else:
            text = (
                "Not installed. Maia-3 models the moves players of each rating make: with it, the estimated Elo "
                "of a game (Candidates page) comes from your moves instead of from your average centipawn loss, "
                "which follows the real rating far less well."
            )
        self.maia_status.setText(text)
        self.maia_status.setStyleSheet("" if busy or self.maia_python or self.maia_model else "color: gray")
        self.maia_off.setEnabled(bool(self.maia_python or self.maia_model) and not busy)
        self.maia_dl.setEnabled(not busy)
        self.maia_py.setEnabled(not busy)

    def download_maia(self) -> None:
        def progress(what: str, done: int, total: int) -> None:
            pct = f" {100 * done // total}%" if total else ""
            mw.taskman.run_on_main(lambda: self._show_maia(f"Downloading {what}…{pct}"))

        def ok(path: str) -> None:
            self.maia_model, self.maia_python, self.maia_off_chosen = path, "", False
            self._show_maia()
            tooltip("Maia-3 is ready")

        def fail(e: Exception) -> None:
            self._show_maia()
            if not self.maia_cancel.is_set():
                showWarning(f"Maia-3 could not be installed:\n{e}", parent=self)

        self._show_maia("Downloading…")
        dest = str(settings.USER_FILES / "maia")
        _bg(lambda: kmaia.download(dest, progress=progress, cancel=self.maia_cancel), ok, fail)

    def pick_maia_python(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "A Python with the maia3 package")
        if not path:
            return

        def check() -> str:
            kmaia.PythonMaia(path).close()  # starts it and loads the model: raises when it can't
            return path

        def ok(p: str) -> None:
            self.maia_python, self.maia_off_chosen = p, False
            self._show_maia()
            tooltip("Maia-3 is ready")

        def fail(e: Exception) -> None:
            self._show_maia()
            showWarning(f"That Python can't run Maia-3:\n{e}", parent=self)

        self._show_maia("Starting Maia-3 in that Python…")
        _bg(check, ok, fail)

    def maia_not_used(self) -> None:
        self.maia_model = self.maia_python = ""
        self.maia_off_chosen = True
        self._show_maia()

    def _page_annotate(self) -> None:
        f = self._page(
            "Annotating",
            "How good each move of your games was: every position of your games, newest game first, searched "
            "until the grades stop changing; then a full search (every move scored) of the positions that may "
            "hold a puzzle.",
        )
        self.depth = QSpinBox()
        self.depth.setRange(8, 60)
        self.depth.setValue(int(self.cfg.get("sf_depth", 13)))
        self.depth.setToolTip("Positions that may hold a puzzle are searched to this depth, every move scored.")
        f.addRow("Full search depth:", self.depth)
        self.good = self._percent(
            self.cfg.get("good_move", 3.0),
            0.1,
            10,
            "A move this close to the engine's best (in win rate) counts as a correct answer.",
        )
        f.addRow("Good move: within", self.good)
        self.inaccuracy = self._percent(
            self.cfg.get("inaccuracy", 5.0),
            1,
            50,
            "A move losing this much win rate or more is an inaccuracy (?!). Between a good move and this is\n"
            "normal play: no mark.",
        )
        f.addRow("Inaccuracy from:", self.inaccuracy)
        self.annotate_minutes = self._minutes(
            self.cfg.get("annotate_minutes", 10),
            "until every position is annotated",
            "Engine time for each run, after new games arrive. It carries on where it stopped.",
        )
        f.addRow("Time per run:", self.annotate_minutes)
        self.keep = QCheckBox("Keep annotating in the background, at low priority, while Anki is open")
        self.keep.setChecked(bool(self.cfg.get("keep_annotating", False)))
        self.keep.setToolTip(
            "Cards are still made only up to “New cards per run”; annotating ahead makes them come faster.\n"
            "Stop it with Cancel in the progress window or by closing the profile."
        )
        f.addRow("", self.keep)
        self.keep_hours = QDoubleSpinBox()
        self.keep_hours.setRange(0, 72)
        self.keep_hours.setDecimals(1)
        self.keep_hours.setSuffix(" h")
        self.keep_hours.setSpecialValueText("until stopped or everything is annotated")
        self.keep_hours.setValue(float(self.cfg.get("keep_annotating_hours", 0)))
        f.addRow("For at most:", self.keep_hours)
        self.export_annotations = QCheckBox("Add the grades and evaluations to the exported games")
        self.export_annotations.setChecked(bool(self.cfg.get("export_annotations", True)))
        self.export_annotations.setToolTip(
            "In the PGN export (Games page, and Tools → Export games…), each annotated move gets its grade\n"
            "(?!, ?, ??) and the evaluation after it ([%eval]), which Lichess and ChessBase show as a graph.\n"
            "The export folder is written again as more moves are annotated."
        )
        f.addRow("", self.export_annotations)

    def _page_candidates(self) -> None:
        f = self._page(
            "Which mistakes",
            "Which mistakes are worth a puzzle: each game gets its biggest mistakes, up to the limits below, among "
            "the moves that lose more than the minimum.",
        )
        self.min_loss = self._percent(
            self.cfg.get("min_loss", 10.0),
            0.1,
            50,
            "A move you played must lose more than this much win rate, against the best move, to become a puzzle. "
            "Among those, each game gets its biggest mistakes, up to its limits."
            + (
                " A puzzle also needs a clear answer: no other move may lose between a good move and "
                f"{gap:g} points (clear_gap, in the add-on's config; 0 turns it off)."
                if (gap := _number(self.cfg.get("clear_gap"), 10.0))
                else ""
            ),
        )
        f.addRow("A puzzle loses more than:", self.min_loss)
        self.opponent = QCheckBox("Also my opponents' mistakes (played from their side)")
        self.opponent.setChecked(bool(self.cfg.get("include_opponent", False)))
        f.addRow("", self.opponent)
        self._quotas(f)
        self._skip_rules(f)

    def _limit(self, key: str, default: int, tip: str) -> QSpinBox:
        box = QSpinBox()
        box.setRange(-1, 100)
        box.setSpecialValueText("no limit")
        box.setValue(int(self.cfg.get(key, default)))
        box.setToolTip(tip)
        return box

    def _quotas(self, f: QFormLayout) -> None:
        """How many puzzles one game gets: in all, and per game phase (biggest mistake first)."""
        self.max_per_game = self._limit(
            "max_puzzles_per_game",
            3,
            "The most puzzles one game gets, its biggest mistakes first. A phase that has its puzzles lets a smaller "
            "mistake of another phase in, until the game has all of its puzzles.",
        )
        f.addRow("Puzzles per game, at most:", self.max_per_game)
        self.max_phase: dict[str, QSpinBox] = {}
        for phase in ("opening", "middlegame", "endgame"):
            self.max_phase[phase] = self._limit(
                f"max_{phase}_puzzles", 1, f"The most puzzles of one game in the {phase} (0 = none)."
            )
            f.addRow(f"… of them in the {phase}:", self.max_phase[phase])

    def _skip_rules(self, f: QFormLayout) -> None:
        """Games that get no puzzles at all."""
        box = QGroupBox("Games that get no puzzles")
        grid = QGridLayout(box)
        rules = set(self.cfg.get("skip_rules", []))
        self.skip_boxes: dict[str, QCheckBox] = {}
        self.skip_values: dict[str, QDoubleSpinBox] = {}
        for i, (rule, label, key, default, lo, hi, suffix) in enumerate(
            (
                ("won", "Games I won", "", 0, 0, 0, ""),
                ("accuracy", "My accuracy above", "skip_accuracy_above", 85.0, 0, 100, " %"),
                ("elo", "My estimated Elo above", "", 0, 0, 0, ""),
                ("acpl", "My average error per move below", "skip_acpl_below", 30.0, 0, 500, " points"),
            )
        ):
            check = QCheckBox(label)
            check.setChecked(rule in rules)
            self.skip_boxes[rule] = check
            grid.addWidget(check, i, 0)
            if key:
                spin = QDoubleSpinBox()
                spin.setRange(lo, hi)
                spin.setDecimals(0)
                spin.setSuffix(suffix)
                spin.setValue(float(self.cfg.get(key, default)))
                self.skip_values[key] = spin
                grid.addWidget(spin, i, 1)
        self._elo_row(grid, 2)
        self.skip_logic = QComboBox()
        self.skip_logic.addItem("when any of the checked rules holds", "any")
        self.skip_logic.addItem("only when all of the checked rules hold", "all")
        self.skip_logic.setCurrentIndex(max(0, self.skip_logic.findData(str(self.cfg.get("skip_logic", "any")))))
        grid.addWidget(self.skip_logic, 4, 0, 1, 2)
        box.setToolTip(
            "Measured on your moves after the opening (accuracy and centipawn loss also leave out positions already "
            "decided or with a forced mate). With fewer than 10 such moves a rule can't tell, and the game gets its "
            "puzzles. The Elo comes from Maia-3 when it is installed (Engine page), a noisy measure for one game. "
            "Without it, from the average centipawn loss, a much rougher guess."
        )
        f.addRow(box)

    # The Elo threshold, on Lichess's and Chess.com's scales side by side: changing one shows the other.
    def _elo_row(self, grid: QGridLayout, row: int) -> None:
        self.elo_home, self.elo_tc = kratings.LICHESS, ""  # your games' site and time class, found in the background
        self.elo_edited = ""  # the site whose field was changed last ("": keep the stored setting)
        self.elo_syncing = False
        self.elo_spins: dict[str, QDoubleSpinBox] = {}
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        for site, name in ((kratings.LICHESS, "Lichess"), (kratings.CHESSCOM, "Chess.com")):
            spin = QDoubleSpinBox()
            spin.setRange(0, 3500)
            spin.setDecimals(0)
            spin.setPrefix(f"{name} ")
            spin.valueChanged.connect(lambda _v, s=site: self._elo_changed(s))
            self.elo_spins[site] = spin
            line.addWidget(spin)
        self.elo_note = QLabel()
        self.elo_note.setStyleSheet("color: gray")
        line.addWidget(self.elo_note)
        holder = QWidget()
        holder.setLayout(line)
        holder.setToolTip(
            "The same player rates higher on Lichess than on Chess.com (by 200–500 points for beginners, less higher "
            "up; ChessGoals' rating comparison). Set either: the other shows the same level. Each game is judged at "
            "its own time control."
        )
        grid.addWidget(holder, row, 1)
        self._fill_elo()
        _bg(self._elo_context, self._elo_context_done, lambda e: None)

    def _fill_elo(self) -> None:
        """The stored threshold in its site's field (yours by default), the other converted."""
        site = str(self.cfg.get("skip_elo_site", "")) or self.elo_home
        site = site if site in kratings.SITES else kratings.LICHESS
        self._set_elo(site, float(self.cfg.get("skip_elo_above", 2000.0)))

    def _set_elo(self, site: str, value: float) -> None:
        other = kratings.CHESSCOM if site == kratings.LICHESS else kratings.LICHESS
        self.elo_syncing = True
        try:
            self.elo_spins[site].setValue(value)
            self.elo_spins[other].setValue(round(kratings.convert(value, site, other, self.elo_tc)))
        finally:
            self.elo_syncing = False
        self.elo_note.setText(f"({self.elo_tc or 'blitz'})")

    def _elo_changed(self, site: str) -> None:
        if self.elo_syncing:
            return
        self.elo_edited = site
        self._set_elo(site, self.elo_spins[site].value())

    def _elo_context(self) -> tuple[str, str]:
        cache = SqliteCache(settings.CACHE_PATH)
        try:
            games = kextract.games_of(settings.core_config(self.cfg), cache)
        finally:
            cache.close()
        return kratings.home_site(games), kratings.main_time_class(games)

    def _elo_context_done(self, found: tuple[str, str]) -> None:
        self.elo_home, self.elo_tc = found
        if self.elo_edited:
            self._set_elo(self.elo_edited, self.elo_spins[self.elo_edited].value())
        else:
            self._fill_elo()

    def _page_puzzles(self) -> None:
        f = self._page(
            "Puzzles",
            "Each candidate gets the full search and, when it holds up, a note: the position before the "
            "mistake and the punishment after it, plus a note for each later position where the choice "
            "matters. It runs whenever there are candidates.",
        )
        self.deck = QLineEdit(self.cfg.get("deck", "Knightly Review"))
        f.addRow("Deck:", self.deck)
        self.card_days = QDoubleSpinBox()
        self.card_days.setRange(0.0, 30.0)
        self.card_days.setSingleStep(0.5)
        self.card_days.setDecimals(1)
        self.card_days.setSuffix(" days")
        self.card_days.setValue(float(self.cfg.get("new_card_days", 1.0)))
        self.card_days.setToolTip(
            "New cards are made as the deck needs them: enough for today's new cards (the deck's new cards per "
            "day, less the ones studied today and the ones still waiting) and for this many days more. "
            "Then the engine goes back to annotating."
        )
        f.addRow("New cards to keep in reserve:", self.card_days)
        self.card_days_hint = QLabel()
        self.card_days_hint.setWordWrap(True)
        f.addRow("", self.card_days_hint)
        self.card_days.valueChanged.connect(self._card_days_changed)
        self.deck.textChanged.connect(self._card_days_changed)
        self._card_days_changed()
        self.minutes = self._minutes(
            self.cfg.get("analysis_minutes", 10),
            "until the cards are found",
            "Engine time for confirming puzzles and making their cards, each time it runs.",
        )
        f.addRow("Time per run:", self.minutes)
        self._answers(f)

    def _card_days_changed(self, *_args) -> None:
        """Show what the reserve means for the deck as it is now."""
        try:
            q = collection.new_queue(mw.col, self.deck.text().strip()) if mw.col is not None else None
        except Exception:
            log.exception("could not read the deck's new cards")
            q = None
        if q is None:
            self.card_days_hint.setText("")
            return
        cfg = settings.core_config({**self.cfg, "new_card_days": self.card_days.value()})
        want = knewcards.want(cfg, q)
        self.card_days_hint.setText(
            f"Now: {q.per_day} new cards a day, {q.studied} studied today, {q.waiting} waiting. "
            + (f"{want} more to make." if want else "Enough waiting: no new cards for now.")
        )

    # The grades a card can accept, in the card's own order (card/src/settingsPanel.ts NAG_ORDER).
    ANSWER_NAGS: ClassVar[tuple[tuple[int, str], ...]] = (
        (3, "!! brilliant"),
        (8, "□ only move"),
        (1, "! good"),
        (5, "!? interesting"),
        (6, "?! dubious"),
        (2, "? mistake"),
        (4, "?? blunder"),
    )

    def _answers(self, f: QFormLayout) -> None:
        """Which answers count, for every device: the card templates' settings (the card's ⚙ can still change
        them on one device)."""
        self.answers = collection.answer_settings(mw.col) if mw and mw.col else None
        box = QGroupBox("Which answers count, on every device")
        lay = QVBoxLayout(box)
        grid = QGridLayout()
        accept = set((self.answers or {}).get("acceptNags", [1, 3, 5, 8]))
        self.accept_boxes: dict[int, QCheckBox] = {}
        for i, (nag, label) in enumerate(self.ANSWER_NAGS):
            cb = QCheckBox(label)
            cb.setChecked(nag in accept)
            self.accept_boxes[nag] = cb
            grid.addWidget(cb, i // 4, i % 4)
        lay.addWidget(QLabel("Moves graded:"))
        lay.addLayout(grid)
        self.accept_neutral = QCheckBox("Also moves a little worse than a good move, but no inaccuracy (no grade)")
        self.accept_neutral.setChecked(bool((self.answers or {}).get("acceptNeutral", False)))
        self.strict_mate = QCheckBox("In a forced mate, only the fastest mate")
        self.strict_mate.setChecked(bool((self.answers or {}).get("strictMate", False)))
        lay.addWidget(self.accept_neutral)
        lay.addWidget(self.strict_mate)
        note = QLabel(
            "Saved into the card templates, so they sync to your other devices. ⚙ on a card can still change them "
            "on one device."
            if self.answers is not None
            else "Available once Knightly Review's note type is in this profile."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: gray")
        lay.addWidget(note)
        box.setEnabled(self.answers is not None)
        f.addRow(box)

    def _save_answers(self) -> bool:
        """Write which answers count into the templates when they changed. False (and a warning) when no grade
        is chosen."""
        if self.answers is None or not (mw and mw.col):
            return True
        nags = [n for n, _ in self.ANSWER_NAGS if self.accept_boxes[n].isChecked()]
        if not nags:
            self._go("Puzzles")
            showWarning("Choose at least one grade that counts as a correct answer.", parent=self)
            return False
        values = {
            "acceptNags": nags,
            "acceptNeutral": self.accept_neutral.isChecked(),
            "strictMate": self.strict_mate.isChecked(),
        }
        if values != {k: self.answers.get(k) for k in values}:
            collection.set_answer_settings(mw.col, values)
        return True

    def _page_study(self) -> None:
        f = self._page(
            "Other players",
            "Guess-the-move cards from the games of the accounts marked as another player's (Games page): a "
            "position you also reach, where they played a good move you never played there. You play their "
            "move, then their next ones while those stay good. Any good move counts; the back says which one "
            "they played (on a card, ⚙ → “only their move counts” changes that).",
        )
        self.guess_cards = QSpinBox()
        self.guess_cards.setRange(0, 100)
        self.guess_cards.setSpecialValueText("none")
        self.guess_cards.setValue(int(self.cfg.get("guess_cards", 5)))
        f.addRow("New cards per run:", self.guess_cards)
        self.guess_line = QSpinBox()
        self.guess_line.setRange(1, 6)
        self.guess_line.setValue(int(self.cfg.get("guess_line_moves", 3)))
        self.guess_line.setToolTip("Their moves you play on one card: the first, and the ones after it.")
        f.addRow("Their moves per card:", self.guess_line)
        self.guess_from = QSpinBox()
        self.guess_from.setRange(0, 60)
        self.guess_from.setValue(int(self.cfg.get("guess_from_ply", 8)))
        self.guess_from.setToolTip("Half-moves played before the position: earlier positions are everyone's.")
        f.addRow("From half-move:", self.guess_from)
        self.compare_others = QCheckBox("Compare them with you in the statistics")
        self.compare_others.setToolTip(
            "Annotate their moves too, once all of yours are (more engine time), so Statistics can show their "
            "inaccuracies, mistakes and blunders beside yours."
        )
        self.compare_others.setChecked(bool(self.cfg.get("compare_others", False)))
        f.addRow(self.compare_others)

    def _page_notes(self) -> None:
        f = self._page(
            "Notes in Anki",
            "What happens to the Knightly notes already in your collection. Rescheduling is left to you "
            "(Anki's own tools).",
        )
        self.update_notes = QCheckBox(
            "Keep them up to date (rebuild notes from older versions, refresh the Notes field)"
        )
        self.update_notes.setChecked(bool(self.cfg.get("update_notes", True)))
        self.update_tags = QCheckBox("Replace their knightly:: tags when they are written again")
        self.update_tags.setChecked(bool(self.cfg.get("update_tags", True)))
        self.suspend_outdated = QCheckBox("Suspend notes from older versions that can no longer be kept up to date")
        self.suspend_outdated.setChecked(bool(self.cfg.get("suspend_outdated", False)))
        self.suspend_outdated.setToolTip(
            "Notes made by versions before puzzle keys, and notes made under older rules whose game is no\n"
            "longer among your games. Unsuspend one in the browser to keep it; Undo reverts the write."
        )
        for w in (self.update_notes, self.update_tags, self.suspend_outdated):
            f.addRow(w)

    def _auto_engines(self, found) -> None:
        for e in found:
            if not self.engine_path:
                self.engine_path = e.path
                self._show_engine(e.name)

    def _show_engine(self, name: str = "") -> None:
        if self.engine_path:
            self.engine.setText(f"{name or 'Stockfish'}: {self.engine_path}")
        else:
            self.engine.setText("<b>Not found.</b> Press “Change…” to find or install Stockfish.")

    def pick_engine(self) -> None:
        d = EngineDialog(self, self.engine_path)
        if d.exec() and d.path:
            self.engine_path = d.path
            self._show_engine()

    def pick_export_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Export games to", self.export_dir.text())
        if d:
            self.export_dir.setText(d)

    # Lichess login
    def _show_login(self) -> None:
        sec = settings.secrets()
        if sec.get("lichess_token"):
            self.login_btn.setText("Log out")
            self.login_status.setText(f"Logged in as {sec.get('lichess_login', '?')} (faster downloads).")
        else:
            self.login_btn.setText("Log in…")
            self.login_status.setText(
                "Optional: logging in makes downloads faster. Your password stays on lichess.org."
            )
        self.login_status.setStyleSheet("color: gray")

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
            name = kl.account(token).get("username", "")
            return token, name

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
        if not (any(a["source"] != "pgn" for a in accounts) or self.pgn.paths()):
            self._go("Games")
            showWarning("Add a Lichess or Chess.com account, or a PGN file.", parent=self)
            return
        if not self.engine_path:
            self._go("Engine")
            showWarning("Choose Stockfish first (press “Change…” on the Engine page).", parent=self)
            return
        classes = [tc for tc, box in self.time_classes.items() if box.isChecked()]
        if not classes:
            self._go("Games")
            showWarning("Choose at least one time control.", parent=self)
            return
        if not self._save_answers():
            return
        keep = self.keep.isChecked()
        if (
            keep
            and not self.cfg.get("keep_annotating", False)
            and not askUser(
                "Annotating in the background uses the CPU, at low priority, for as long as "
                "you chose.\n\n• Laptops: the battery drains faster.\n• Heat and fan noise.\n"
                "• Lower “Threads” to leave room for other programs.\n\n"
                "It stops with Cancel in the progress "
                "window or when you close the profile.\n\nTurn it on?",
                parent=self,
            )
        ):
            return
        for old in ("engine_path", "use_lc0", "lc0_path", "keep_running", "keep_running_hours"):  # no longer used
            self.cfg.pop(old, None)
        self.cfg.update(
            accounts=accounts,
            pgn_paths=self.pgn.paths(),
            export_dir=self.export_dir.text().strip(),
            contact_email=self.contact.text().strip(),
            history_days=0 if self.all_time.isChecked() else self.days.value(),
            time_classes=classes,
            rated_only=self.rated_only.isChecked(),
            inaccuracy=round(self.inaccuracy.value(), 2),
            min_loss=round(self.min_loss.value(), 2),
            stockfish_path=self.engine_path,
            sf_depth=self.depth.value(),
            hash_mb=self.hash.value(),
            maia_model=self.maia_model,
            maia_python=self.maia_python,
            maia_off=self.maia_off_chosen,
            deck=self.deck.text().strip() or "Knightly Review",
            new_card_days=round(self.card_days.value(), 1),
            guess_cards=self.guess_cards.value(),
            guess_line_moves=self.guess_line.value(),
            guess_from_ply=self.guess_from.value(),
            compare_others=self.compare_others.isChecked(),
            analysis_minutes=self.minutes.value(),
            annotate_minutes=self.annotate_minutes.value(),
            keep_annotating=keep,
            keep_annotating_hours=round(self.keep_hours.value(), 1),
            export_annotations=self.export_annotations.isChecked(),
            include_opponent=self.opponent.isChecked(),
            max_puzzles_per_game=self.max_per_game.value(),
            max_opening_puzzles=self.max_phase["opening"].value(),
            max_middlegame_puzzles=self.max_phase["middlegame"].value(),
            max_endgame_puzzles=self.max_phase["endgame"].value(),
            skip_rules=[rule for rule, box in self.skip_boxes.items() if box.isChecked()],
            skip_logic=self.skip_logic.currentData(),
            **{key: spin.value() for key, spin in self.skip_values.items()},
            **(
                {"skip_elo_site": self.elo_edited, "skip_elo_above": self.elo_spins[self.elo_edited].value()}
                if self.elo_edited
                else {}
            ),
            update_on_startup=self.on_start.isChecked(),
            update_every_hours=self.every.value(),
            threads=self.threads.value(),
            good_move=round(self.good.value(), 2),
            update_notes=self.update_notes.isChecked(),
            update_tags=self.update_tags.isChecked(),
            suspend_outdated=self.suspend_outdated.isChecked(),
            setup_done=True,
        )
        if self.first_run and self.start_with.currentData() != kprofiles.SERIOUS:
            # the profile's values go over the defaults this window started from (#98)
            # a value the user changed (on this page, or in the card) is kept
            shipped_card = collection.shipped_card_settings() or {}
            if mw.col is not None:
                collection.ensure_installed(mw.col)  # on a new collection the note type comes first
                stored_card = collection.card_settings(mw.col) or {}
            else:
                stored_card = {}
            self.cfg, card = kprofiles.apply(
                self.cfg,
                stored_card,
                self.start_with.currentData(),
                settings.defaults(),
                shipped_card,
            )
            if mw.col is not None:
                collection.set_card_settings(mw.col, card)
        # what the cards stored meanwhile (one-time notes shown) is kept, not this window's older copy
        self.cfg["seen_notes"] = settings.load().get("seen_notes") or self.cfg.get("seen_notes") or []
        settings.save(self.cfg)
        updater.reschedule()
        self.accept()
        if askUser(
            "Settings saved. Fetch and analyse your games now?\n\n"
            "The first update can take a few minutes; Anki stays usable meanwhile."
        ):
            start_update()

    def reject(self) -> None:
        self.maia_cancel.set()
        if self.login:
            self.login.close()
        if not self.cfg.get("setup_done"):
            cfg = settings.load()
            cfg["setup_done"] = True  # don't nag on every start; Tools menu has Settings
            settings.save(cfg)
        super().reject()


# ---------------------------------------------------------------- progress window


class ProgressWindow(QDialog):
    """One row per stage (its progress and its last result), the engine at work, and a log of everything."""

    ORDER: ClassVar[tuple[str, ...]] = (
        "build",
        "study",
        "manage",
        "annotate",
        "select",
        "extract",
    )  # whose engine to show

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("Knightly Review – progress")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        lay = QVBoxLayout(self)
        self.label = QLabel()
        self.label.setWordWrap(True)
        f = self.label.font()
        f.setBold(True)
        self.label.setFont(f)
        lay.addWidget(self.label)

        # Something to play while the first update runs (#92): shown until there are cards of the user's own.
        self.sample_btn = QPushButton("Play sample puzzles while you wait")
        self.sample_btn.setToolTip(
            f"Adds a few puzzles from other players' games, in the deck “{collection.SAMPLE_DECK}”, and opens it. "
            "Your own puzzles go in their own deck as they are made. Delete the sample deck whenever you like."
        )
        self.sample_btn.clicked.connect(self._play_samples)
        self.sample_btn.setVisible(False)
        lay.addWidget(self.sample_btn)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.rows: dict[str, tuple[QProgressBar, QLabel]] = {}
        for i, (name, label, _state) in enumerate(updater.stages()):
            bar, info = QProgressBar(), QLabel()
            bar.setTextVisible(True)
            info.setStyleSheet("color: gray")
            info.setWordWrap(True)
            run = QPushButton("Run")
            run.setToolTip(f"Run “{label}” now (and the stages after it, when it has something new).")
            run.clicked.connect(lambda _=False, n=name: updater.run(n))
            grid.addWidget(QLabel(label), 2 * i, 0)
            grid.addWidget(bar, 2 * i, 1)
            grid.addWidget(run, 2 * i, 2)
            grid.addWidget(info, 2 * i + 1, 1, 1, 2)
            self.rows[name] = (bar, info)
        # The engine's row: live depth of the search in progress.
        n = 2 * len(self.rows)
        self.engine_name, self.engine_bar, self.engine_info = QLabel(), QProgressBar(), QLabel()
        self.engine_bar.setRange(0, 1000)
        self.engine_bar.setTextVisible(False)
        self.engine_info.setStyleSheet("color: gray")
        grid.addWidget(self.engine_name, n, 0)
        grid.addWidget(self.engine_bar, n, 1, 1, 2)
        grid.addWidget(self.engine_info, n + 1, 1, 1, 2)
        self.position_info = QLabel()
        self.position_info.setStyleSheet("color: gray")
        grid.addWidget(self.position_info, n + 2, 1, 1, 2)
        lay.addLayout(grid)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log.setPlaceholderText("What each stage does is logged here.")
        lay.addWidget(self.log, 1)
        self._seq = 0

        row = QHBoxLayout()
        update = QPushButton("Update now")
        update.setToolTip("Fetch new games, then every stage after it.")
        update.clicked.connect(lambda: updater.start(manual=True))
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setToolTip("Stop what the stages are doing now (and keeping on annotating).")
        self.cancel_btn.clicked.connect(lambda: updater.stop())
        hide = QPushButton("Hide (keeps running)")
        hide.clicked.connect(self.hide)
        row.addWidget(update)
        row.addWidget(self.cancel_btn)
        row.addStretch()
        row.addWidget(hide)
        lay.addLayout(row)
        self.resize(620, 560)
        updater.listeners.append(self.update_progress)
        self.update_progress(*updater.last)
        self._timer = QTimer(self)  # the numbers come from the stages' trackers, a few times a second
        self._timer.timeout.connect(self._poll)
        self._timer.start(200)
        self._poll()
        self._offer = QTimer(self)  # whether to offer the samples: collection searches, so not with every poll
        self._offer.timeout.connect(self._update_offer)
        self._offer.start(5000)
        self._update_offer()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._update_offer()  # at once, not at the next check

    def _update_offer(self) -> None:
        if not self.isVisible():
            return
        col = mw.col
        try:
            show = (
                updater.sup is not None  # while you wait: the stages are set up (not only while one runs: no flicker)
                and col is not None
                and not collection.has_samples(col)
                and collection.count_notes(col) == 0
            )
        except Exception:
            log.exception("could not check for sample puzzles")
            show = False
        self.sample_btn.setVisible(show)

    def _play_samples(self) -> None:
        self.sample_btn.setEnabled(False)

        def done(did: int) -> None:
            self.sample_btn.setEnabled(True)
            self._update_offer()
            # the profile closed or changed meanwhile; or the samples were there, their deck gone
            if (
                mw.col is None
                or not did
                or (mw.col.decks.get(did, default=False) or {}).get("name") != collection.SAMPLE_DECK
            ):
                return
            mw.col.decks.select(did)
            mw.moveToState("overview")
            mw.activateWindow()

        def failed(e: Exception) -> None:
            self.sample_btn.setEnabled(True)
            showWarning(f"Could not add the sample puzzles: {e}", parent=self)

        updater.add_samples(done, failed)

    def update_progress(self, stage: str, done: int, total: int, msg: str) -> None:
        self.label.setText(msg)
        self._update_log()

    def _poll(self) -> None:
        """Each stage's bar and line, and the engine of the most urgent stage at work."""
        if not self.isVisible():
            return
        from .vendor.knightly.progress import describe

        shown = None
        for name, _label, st in updater.stages():
            bar, info = self.rows[name]
            if st is None:
                bar.setRange(0, 1)
                bar.setValue(0)
                bar.setFormat("not started")
                info.setText("")
                continue
            d = describe(st.tracker.snapshot())
            if st.running:
                if d["stage_ratio"] is None:
                    bar.setRange(0, 0)  # busy
                else:
                    bar.setRange(0, 1000)
                    bar.setValue(int(1000 * d["stage_ratio"]))
                    bar.setFormat("%p %")
                info.setText(" · ".join(x for x in (d["message"], d["stage"], d["budget"]) if x))
                if shown is None or self.ORDER.index(name) < self.ORDER.index(shown[0]):
                    shown = (name, d)
            else:
                bar.setRange(0, 1)
                if st.error:
                    bar.setValue(0)
                    bar.setFormat("cancelled" if st.error == "cancelled" else "failed")
                    info.setText("" if st.error == "cancelled" else st.error)
                elif st.last is not None:
                    bar.setValue(1)
                    when = updater.finished.get(name)
                    bar.setFormat(f"done {time.strftime('%H:%M', time.localtime(when))}" if when else "done")
                    info.setText(st.last.summary)
                else:
                    bar.setValue(0)
                    bar.setFormat("waiting")
                    info.setText("")
        e = shown[1]["engines"].get("stockfish") if shown else None
        for w in (self.engine_name, self.engine_bar, self.engine_info):
            w.setVisible(bool(e))
        if e:
            self.engine_name.setText(e["label"])
            self.engine_bar.setValue(int(1000 * (e["ratio"] or 0)))
            self.engine_info.setText(f"{LABELS_SHORT.get(shown[0], shown[0])}: {e['detail']} · {e['counts']}")
        position = shown[1]["position"] if shown else ""
        self.position_info.setText(position)
        self.position_info.setVisible(bool(position))
        self.cancel_btn.setEnabled(updater.running or updater.keeping)

    def _update_log(self) -> None:
        new = updater.history_since(self._seq)
        if not new:
            return
        sb = self.log.verticalScrollBar()
        at_end = sb.value() >= sb.maximum() - 4
        for seq, line in new:
            self.log.appendPlainText(line)
            self._seq = seq
        if at_end:
            sb.setValue(sb.maximum())


_progress: ProgressWindow | None = None


def show_progress() -> None:
    global _progress
    if _progress is None:
        _progress = ProgressWindow(mw)
    _progress.show()
    _progress.raise_()
    _progress.activateWindow()


def start_update() -> None:
    if updater.running:
        show_progress()
        return
    if updater.start(manual=True):
        show_progress()


def export_games() -> None:
    """Every account's stored games, written as PGN to a folder the user picks."""
    cfg = settings.core_config()
    if not cfg.extract.accounts and not cfg.extract.pgn_paths:
        showWarning("Add an account or a PGN file in the settings first.")
        return
    folder = QFileDialog.getExistingDirectory(mw, "Export games to", cfg.extract.export_dir)
    if not folder:
        return

    def work() -> dict[str, int]:
        cache = SqliteCache(settings.CACHE_PATH)
        try:
            return export_all(cache, cfg, folder)
        finally:
            cache.close()

    def done(files: dict[str, int]) -> None:
        tooltip(f"Exported {sum(files.values())} games to {len(files)} PGN files.", period=4000)

    _bg(work, done, lambda e: showWarning(f"Exporting the games failed: {e}"))


def open_settings(first_run: bool = False) -> None:
    SettingsDialog(mw, first_run=first_run).exec()


def _show_stats() -> None:
    from .stats_window import show_stats

    show_stats()


def setup_menu() -> None:
    menu = mw.form.menuTools.addMenu("Knightly Review")
    for label, fn in (
        ("Update now", start_update),
        ("Show progress", show_progress),
        ("Statistics", _show_stats),
        ("Export games…", export_games),
        ("Settings…", open_settings),
    ):
        a = menu.addAction(label)
        a.triggered.connect(lambda _=False, f=fn: f())
    mw.addonManager.setConfigAction(settings.ADDON, open_settings)
