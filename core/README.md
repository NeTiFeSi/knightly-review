# Core

The Python package `knightly`, no Anki imports.

- `walk.py`: the run. Fetch games, annotate the ones without a file, newest first.
- `tree.py`: which variations a game gets and where they stop.
- `nags.py`, `winpct.py`: the marks, from expected scores.
- `comments.py`: the sentence templates.
- `pgnfiles.py`: one file per game.
- `sources/`: Lichess, Chess.com, PGN files.
- `engine/`: Stockfish (search, discovery, download) and Maia-3.

```bash
python -m unittest discover -s tests
```
