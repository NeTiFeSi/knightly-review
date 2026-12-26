# Core

The Python package `knightly`, no Anki imports.

- `walk.py`: the run. Fetch games, annotate the ones without a file, newest first.
- `tree.py`: which variations a game gets and where they stop.
- `nags.py`, `winpct.py`: the marks, from expected scores.
- `comments.py`: the sentence templates.
- `moveinfo.py`: what a move's comment keeps for the card and the statistics, as `[%kr …]` and other commands.
- `ratings.py`, `ratings.json`: ratings on Lichess and Chess.com, and how one reads on the other. The card reads the same table.
- `reach.py`: from which rating on Maia-3 expects a move.
- `pgnfiles.py`: one file per game.
- `rescale.py`: puts the ratings in the comments of version 0.4 on the scale of the game's site.
- `summary.py`: the two comments about a game as a whole. `history.py`: the games before it. `likeness.py`: the rating its moves resemble.
- `measure.py`: accuracy, phase and expected score, for the comments and the statistics.
- `priority.py`: which mistakes to learn first.
- `stats.py`: the statistics, read from the annotated files. The add-on keeps those of each game in `user_files/statistics.sqlite`, which can be deleted: it is made again.
- `statstore.py`: that file.
- `standing.py`: what stands out in them, better, on par and worse.
- `explore.py`, `database.py`: what a card asks for while you look at it (analysis, your games from a position).
- `sources/`: Lichess, Chess.com, PGN files.
- `engine/`: Stockfish (search, discovery, download) and Maia-3.

```bash
python -m unittest discover -s tests
```
