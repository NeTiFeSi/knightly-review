"""The stages of the app, each with its own settings section, inputs and outputs (tables of the cache):

extract (games) → annotate (moves) → select (puzzle candidates) → build (puzzles, notes) → manage (the notes
already in the collection). `update.run` (the CLI) runs them in turn until nothing is left; the add-on runs them side by side.
"""
