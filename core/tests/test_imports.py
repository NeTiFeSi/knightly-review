"""The core imports itself relatively: the add-on vendors it as `knightly_review.vendor.knightly`, where a top-level
`knightly` package does not exist, so `from knightly.x import y` breaks the add-on at startup."""

import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "knightly"
ABSOLUTE = re.compile(r"^\s*(from knightly(\.|\s)|import knightly\b)", re.MULTILINE)


def test_no_module_imports_the_package_by_its_absolute_name():
    bad = [str(p.relative_to(PACKAGE)) for p in sorted(PACKAGE.rglob("*.py")) if ABSOLUTE.search(p.read_text())]
    assert bad == [], "use relative imports (from .x import y) in these modules"
