"""What the tests share: a temporary collection, a folder of games and the card's files."""

from pathlib import Path

import pytest
from sample import GAME

if not (Path(__file__).parents[1] / "knightly_review" / "vendor" / "knightly").is_dir():
    pytest.exit(
        "The add-on is not built: run `python addon/build.py --dev` first, or only `pytest core/tests`.", returncode=4
    )
try:
    import aqt  # noqa: F401
    from anki.collection import Collection
except ImportError as e:
    pytest.exit(
        f"The add-on's tests need Anki: run `pip install 'aqt[qt]'` first, or only `pytest core/tests` ({e}).",
        returncode=4,
    )

from knightly_review import collection


@pytest.fixture
def col(tmp_path):
    c = Collection(str(tmp_path / "collection.anki2"))
    yield c
    c.close()


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "games"
    path.mkdir()
    return path


@pytest.fixture
def file(folder):
    path = folder / "2026-12-01 Me - Them [lichess-abc].pgn"
    path.write_text(GAME)
    return path


@pytest.fixture
def card_dir(tmp_path):
    path = tmp_path / "card"
    path.mkdir()
    for name in (collection.BUNDLE, "front.html", "back.html", "style.css"):
        (path / name).write_text("{{cloze:Cards}} {{PGN}}" if name.endswith(".html") else name)
    return path
