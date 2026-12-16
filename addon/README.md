# Add-on

Runs the core in a background thread and keeps one note per annotated PGN file. `collection.py` touches the collection, `runner.py` the thread, `ui.py` the windows.

```bash
(cd ../card && npm ci && npm run build)
python build.py --dev            # fills vendor/ and card/
python -m unittest discover -s tests   # needs `pip install anki`
python build.py                  # dist/knightly_review.ankiaddon
```
