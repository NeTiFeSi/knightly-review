# Contributing

Knightly Review is licensed under the AGPL-3.0-or-later; by contributing you agree that your changes are released under it.

`core/` is the Python package (no Anki imports), `addon/` the Anki add-on that bundles it, `card/` the card (TypeScript). Each has a README.

## Check your work

You need Python 3.11+ and Node.js 24+.

```sh
pip install -e core --group core/pyproject.toml:dev
pip install anki
(cd card && npm ci && npm run typecheck && npm test && npm run build)
ruff check . && ruff format --check .
(cd core && python -m unittest discover -s tests)     # no network or engine needed
python addon/build.py --dev
(cd addon && python -m unittest discover -s tests)
```

Try card or add-on changes in real Anki, in a separate profile. **Never test in your own.**

Add a line to `CHANGELOG.md` under "Unreleased" for anything a user would notice.

## Releasing

1. Set `knightly.__version__` in `core/knightly/__init__.py`, then `cd card && npm version <version> --no-git-tag-version`.
2. Move the "Unreleased" section of `CHANGELOG.md` under the new version.
3. Merge, then `git tag -a v<version> -m "v<version>" && git push origin v<version>`. `release.yml` builds and publishes `knightly_review.ankiaddon`.
4. Upload the `.ankiaddon` to AnkiWeb.
