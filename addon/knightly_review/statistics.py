"""Tools → Knightly Review → Statistics: your moves against your opponents'."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from aqt import mw
from aqt.qt import QDialog, QVBoxLayout
from aqt.utils import disable_help_button, restoreGeom, saveGeom
from aqt.webview import AnkiWebView

from . import settings
from .vendor.knightly import stats

PAGE = Path(__file__).with_name("statistics.html")
GEOMETRY = "knightlyStatistics"
READING = """<style>
  #kr-reading { max-width: 420px; margin: 20vh auto 0; padding: 0 20px; text-align: center; font-size: 14px; }
  #kr-reading progress { width: 100%; margin: 12px 0; }
  #kr-reading small { opacity: .65; }
</style>
<div id="kr-reading"><div>Reading your games…</div><progress></progress><br><small></small></div>
<script>
  function krProgress(done, total) {
    const bar = document.querySelector('#kr-reading progress');
    bar.max = total;
    bar.value = done;
    document.querySelector('#kr-reading small').textContent =
      `${done.toLocaleString('en')} of ${total.toLocaleString('en')}. Next time only new and changed games are read.`;
  }
</script>"""


class StatisticsDialog(QDialog):
    def __init__(self) -> None:
        super().__init__(mw)
        self.setWindowTitle("Knightly Review – statistics")
        disable_help_button(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.web = AnkiWebView(self)
        lay.addWidget(self.web)
        self.closed = threading.Event()
        self._told = 0.0
        self.web.stdHtml(READING, context=self)
        self.resize(1100, 860)
        restoreGeom(self, GEOMETRY)

    def progress(self, done: int, total: int) -> None:
        """Called from the thread that reads the games."""
        now = time.monotonic()
        if now - self._told >= 0.2:
            self._told = now
            mw.taskman.run_on_main(lambda: self._progress(done, total))

    def _progress(self, done: int, total: int) -> None:
        if not self.closed.is_set():
            self.web.eval(f"krProgress({done}, {total})")

    def show_data(self, data: dict[str, Any]) -> None:
        embedded = json.dumps(data).replace("</", "<\\/")
        self.web.stdHtml(PAGE.read_text(encoding="utf-8").replace("__DATA__", embedded), context=self)

    def done(self, result: int) -> None:
        self.closed.set()
        saveGeom(self, GEOMETRY)
        self.web.cleanup()
        super().done(result)


_dialog: StatisticsDialog | None = None


def _closed() -> None:
    global _dialog
    _dialog = None


def open_statistics() -> None:
    global _dialog
    if _dialog is not None:
        _dialog.activateWindow()
        _dialog.raise_()
        return
    opts = settings.options()
    folder = Path(opts.pgn_dir).expanduser()
    names = [a.name for a in opts.accounts]
    dialog = _dialog = StatisticsDialog()
    dialog.finished.connect(_closed)
    dialog.show()

    def read() -> dict[str, Any] | None:
        return stats.of_folder(folder, names, settings.STATISTICS_PATH, dialog.progress, dialog.closed)

    def done(future) -> None:
        if dialog.closed.is_set():
            return
        try:
            data = future.result()
        except Exception:
            dialog.reject()
            raise
        dialog.show_data(data)

    mw.taskman.run_in_background(read, done, uses_collection=False)
