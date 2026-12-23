# Core

The Python package `knightly`, no Anki imports.

- `walk.py`: the run. Fetch games, annotate the ones without a file, newest first.
- `tree.py`: which variations a game gets and where they stop.
- `nags.py`, `winpct.py`: the marks, from expected scores.
- `comments.py`: the sentence templates.
- `pgnfiles.py`: one file per game.
- `summary.py`: the two comments about a game as a whole.
- `priority.py`: which mistakes to learn first.
- `stats.py`: the statistics, read from the annotated files.
- `standing.py`: what stands out in them, better, on par and worse.
- `explore.py`, `database.py`: what a card asks for while you look at it (analysis, your games from a position).
- `sources/`: Lichess, Chess.com, PGN files.
- `engine/`: Stockfish (search, discovery, download) and Maia-3.

```bash
python -m unittest discover -s tests
```
