"""Tools → Knightly Review → Statistics: your moves against your opponents'."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aqt import mw
from aqt.qt import QDialog, QVBoxLayout
from aqt.utils import disable_help_button, restoreGeom, saveGeom, tooltip
from aqt.webview import AnkiWebView

from . import settings
from .vendor.knightly import stats

PAGE = Path(__file__).with_name("statistics.html")
GEOMETRY = "knightlyStatistics"


class StatisticsDialog(QDialog):
    def __init__(self, data: dict[str, Any]):
        super().__init__(mw)
        self.setWindowTitle("Knightly Review – statistics")
        disable_help_button(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.web = AnkiWebView(self)
        lay.addWidget(self.web)
        embedded = json.dumps(data).replace("</", "<\\/")
        self.web.stdHtml(PAGE.read_text(encoding="utf-8").replace("__DATA__", embedded), context=self)
        self.resize(1100, 860)
        restoreGeom(self, GEOMETRY)

    def done(self, result: int) -> None:
        saveGeom(self, GEOMETRY)
        self.web.cleanup()
        super().done(result)


_dialog: StatisticsDialog | None = None


def _closed() -> None:
    global _dialog
    _dialog = None


def open_statistics() -> None:
    if _dialog is not None:
        _dialog.activateWindow()
        _dialog.raise_()
        return
    opts = settings.options()
    folder = Path(opts.pgn_dir).expanduser()
    names = [a.name for a in opts.accounts]

    def done(future) -> None:
        global _dialog
        data = future.result()
        if _dialog is None:
            _dialog = StatisticsDialog(data)
            _dialog.finished.connect(_closed)
            _dialog.show()

    tooltip("Reading your games…", period=1500)
    mw.taskman.run_in_background(lambda: stats.of_folder(folder, names), done, uses_collection=False)
