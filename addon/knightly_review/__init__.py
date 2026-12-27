"""Knightly Review for Anki desktop: annotates your own games and makes a card for each of your mistakes.

Tools → Knightly Review (runner.py, ui.py; the chess work is the bundled core in vendor/knightly).
"""

from aqt import mw

if mw is not None:  # it is in the tests
    from . import expand, runner, ui

    expand.setup()
    runner.setup()
    ui.setup_menu()
