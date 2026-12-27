"""Import rewriting for bundled packages, and that the bundle imports without a global `chess`."""

import subprocess
import sys
import textwrap

from vendoring import rewrite_imports, vendor_tree


def test_forms():
    src = textwrap.dedent("""\
        import chess
        import chess.pgn
        from chess import Board
        from chess.engine import Limit
        import chessboard
        import os
        from . import cache
        def f():
            import chess.svg  # lazy
        """)
    out = rewrite_imports(src, {"chess"}, depth=2)
    assert out.splitlines() == [
        "from ... import chess",
        "from ... import chess; from ...chess import pgn as _kr_pgn",
        "from ...chess import Board",
        "from ...chess.engine import Limit",
        "import chessboard",
        "import os",
        "from . import cache",
        "def f():",
        "    from ... import chess; from ...chess import svg as _kr_svg  # lazy",
    ]


def test_bundle_imports_in_isolation(tmp_path):
    """A package named like an AnkiWeb add-on (digits) imports its own copy, never a global one."""
    pkg = tmp_path / "addon123"
    (pkg / "vendor" / "lib").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "vendor" / "__init__.py").write_text("")
    src = tmp_path / "src" / "lib"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("VALUE = 'ours'\n")
    (src / "sub.py").write_text("import lib\nGOT = lib.VALUE\n")
    (src / "data").mkdir()
    (src / "data" / "table.tsv").write_text("a\tb\n")
    (src / "data" / "table.json").write_text("{}")
    (src / "notes.txt").write_text("not shipped\n")
    vendor_tree(src, pkg / "vendor" / "lib", {"lib"})
    assert (pkg / "vendor" / "lib" / "data" / "table.tsv").is_file()
    assert (pkg / "vendor" / "lib" / "data" / "table.json").is_file()
    assert not (pkg / "vendor" / "lib" / "notes.txt").exists()
    # A different global `lib` on sys.path must not be picked up.
    (tmp_path / "lib.py").write_text("VALUE = 'theirs'\n")
    code = "import addon123.vendor.lib.sub as s, sys; print(s.GOT, 'lib' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(tmp_path)!r}); {code}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert out == ["ours", "False"]
