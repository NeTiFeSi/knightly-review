"""Check the documentation against the repository: `python tools/check_docs.py` (no dependencies; run from anywhere).

- every relative link and image in the Markdown files points at a file that exists, and a `#anchor` at a heading that
  exists (GitHub's rule for the anchor of a heading);
- every file in docs/img and every video in docs/video is used by some page;
- every step of a video storyboard (docs/video/*.md) names an action the generator has (card/e2e/video.mjs);
- every setting key a page writes in code (`snake_case`, `camelCase`) is a word of the source: the add-on's and core's
  settings, the card's settings (card/src), so a renamed or removed key breaks the build, not a reader.

Exit status 1 with one line per problem.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = [*sorted((ROOT / "docs").glob("*.md")), *sorted((ROOT / "docs/video").glob("*.md"))]
PAGES += [ROOT / "README.md", ROOT / "CONTRIBUTING.md"]
RAW = "https://raw.githubusercontent.com/NeTiFeSi/knightly-review/master/"
SOURCE_DIRS = ["core/knightly", "addon/knightly_review", "card/src", "card/templates"]
SOURCE_SUFFIXES = {".py", ".ts", ".json", ".html", ".css", ".md"}

LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$", re.MULTILINE)
CODE_SPAN = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")
CAMEL = re.compile(r"^[a-z]+(?:[A-Z][a-z0-9]+)+$")
# words in code that are not settings of this project (an option of another tool, a field of a format)
NOT_KEYS = {
    "user_id", "api_key", "max_new", "pip_install", "play_out", "good_move", "bin_search", "iphone_x",
    "snake_case", "camelCase", "chess_com", "vs_code", "e_mail", "pgn_file",
}  # fmt: skip


def slug(heading: str) -> str:
    """GitHub's anchor of a heading."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # a link keeps its text
    text = text.replace("`", "").lower()
    text = re.sub(r"[^\w\- ]", "", text, flags=re.UNICODE)
    return text.strip().replace(" ", "-")


def anchors(path: Path) -> set[str]:
    text = FENCE.sub("", path.read_text(encoding="utf-8"))
    seen: dict[str, int] = {}
    out = set()
    for _, title in HEADING.findall(text):
        s = slug(title)
        n = seen.get(s, 0)
        seen[s] = n + 1
        out.add(s if n == 0 else f"{s}-{n}")
    return out


def check_links(problems: list[str], used: set[Path]) -> None:
    cache: dict[Path, set[str]] = {}
    for page in PAGES:
        text = FENCE.sub("", page.read_text(encoding="utf-8"))
        for target in LINK.findall(text):
            if target.startswith(RAW):  # a picture served from this repository, for pages shown elsewhere (AnkiWeb)
                target = os.path.relpath(ROOT / target.removeprefix(RAW), page.parent)
            elif re.match(r"^(https?:|mailto:)", target):
                continue
            file, _, frag = target.partition("#")
            dest = page if not file else (page.parent / file).resolve()
            rel = page.relative_to(ROOT)
            if not dest.exists():
                problems.append(f"{rel}: the link {target} points at nothing")
                continue
            used.add(dest)
            if frag and dest.suffix == ".md":
                found = cache.setdefault(dest, anchors(dest))
                if frag not in found:
                    problems.append(f"{rel}: {target}: {dest.name} has no heading #{frag}")


def check_orphans(problems: list[str], used: set[Path]) -> None:
    # an inline player is a bare github.com/user-attachments link, so a video is used by its "MP4 file" link
    for folder, suffixes in (("docs/img", {".png", ".gif", ".jpg", ".svg"}), ("docs/video", {".mp4"})):
        for f in sorted((ROOT / folder).iterdir()):
            if f.suffix in suffixes and f.resolve() not in used:
                problems.append(f"{f.relative_to(ROOT)}: no page uses it")


def generator_actions() -> set[str]:
    text = (ROOT / "card/e2e/video.mjs").read_text(encoding="utf-8")
    return {quoted or bare for quoted, bare in re.findall(r"^\s+async (?:'([\w-]+)'|(\w+))\(", text, re.MULTILINE)}


def check_storyboards(problems: list[str]) -> None:
    known = generator_actions()
    for sb in sorted((ROOT / "docs/video").glob("*.md")):
        if sb.name == "README.md":
            continue
        steps = re.findall(r"^- `([^`]+)` — .+$", sb.read_text(encoding="utf-8"), re.MULTILINE)
        if not steps:
            problems.append(f"{sb.relative_to(ROOT)}: no steps (`- `action` — narration`)")
        for step in steps:
            action = step.split()[0]
            if action not in known:
                problems.append(f"{sb.relative_to(ROOT)}: the action {action!r} is not in card/e2e/video.mjs")


def source_words() -> set[str]:
    words: set[str] = set()
    for d in SOURCE_DIRS:
        for f in (ROOT / d).rglob("*"):
            if f.is_file() and f.suffix in SOURCE_SUFFIXES and "node_modules" not in f.parts:
                words.update(re.findall(r"[A-Za-z0-9_]+", f.read_text(encoding="utf-8", errors="ignore")))
    return words


def check_keys(problems: list[str]) -> None:
    words = source_words()
    for page in PAGES:
        text = FENCE.sub("", page.read_text(encoding="utf-8"))
        for span in sorted(set(CODE_SPAN.findall(text))):
            if (SNAKE.match(span) or CAMEL.match(span)) and span not in NOT_KEYS and span not in words:
                problems.append(
                    f"{page.relative_to(ROOT)}: `{span}` is not a word of the source (a setting renamed or removed?)"
                )


def main() -> int:
    problems: list[str] = []
    used: set[Path] = set()
    check_links(problems, used)
    check_orphans(problems, used)
    check_storyboards(problems)
    check_keys(problems)
    for p in problems:
        print(p)
    print(f"{len(PAGES)} pages checked, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
