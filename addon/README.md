# Add-on

Runs the core in a background thread and keeps one note per annotated PGN file. `collection.py` touches the collection, `order.py` the order of its new cards, `runner.py` the thread, `ui.py` and `statistics.py` the windows, `expand.py` what a card asks for during a review, `session.py` the game behind its back, `live.py` the searches for it, `games.py` your games by position, `mobile.py` the engines for AnkiDroid.

```bash
(cd ../card && npm ci && npm run build)
python build.py --dev            # fills vendor/ and card/
python -m unittest discover -s tests   # needs `pip install anki`
python build.py                  # dist/knightly_review.ankiaddon
```
