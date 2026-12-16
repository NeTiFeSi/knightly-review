"""Knightly Review for Anki desktop: annotates your own games and makes a card for each of your mistakes.

Tools → Knightly Review (runner.py, ui.py; the chess work is the bundled core in vendor/knightly).
"""

try:
    from aqt import mw
except ImportError:  # imported by tests, without the Anki GUI
    mw = None

if mw is not None:
    from . import expand, runner, ui

    expand.setup()
    runner.setup()
    ui.setup_menu()
