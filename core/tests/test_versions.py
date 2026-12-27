"""The release version lives in `knightly.__version__`; everything else must follow it."""

import json
from pathlib import Path

import knightly

ROOT = Path(__file__).resolve().parents[2]


def test_card_package_json() -> None:
    pkg = json.loads((ROOT / "card" / "package.json").read_text())
    assert pkg["version"] == knightly.__version__


def test_card_package_lock() -> None:
    lock = json.loads((ROOT / "card" / "package-lock.json").read_text())
    assert lock["version"] == knightly.__version__
    assert lock["packages"][""]["version"] == knightly.__version__
