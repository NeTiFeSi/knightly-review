"""Knightly Review core: fetch games, annotate them into PGN files, and read statistics back out of those.

Pure Python with no Anki imports, so the same code runs inside the Anki add-on
(vendored), from the command line, and later in a companion process or a server.
Internal imports are relative; `chess` is imported by name and rewritten by the
add-on's build when vendored.
"""

__version__ = "0.4.1"
USER_AGENT = f"knightly-review/{__version__} (+https://github.com/NeTiFeSi/knightly-review)"
