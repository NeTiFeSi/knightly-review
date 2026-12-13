"""The lines the card judged (#138): a move the review note does not store, judged by Stockfish lite and played on.

The `Judged` field of a note holds JSON: {card key: {line: {"moves": [UCI…], "loss": win% given up, "count": n}}}, where
`line` is the moves joined by spaces. `count` is how often the line was played through; merging keeps the larger
count, as the visit counts do, so a device never lowers what another saved. Core writes the PGN and never this
field, so a rebuild keeps the judged lines.
"""

from __future__ import annotations

import json
from typing import Any

FIELD = "Judged"


def parse(text: str | None) -> dict[str, dict[str, dict[str, Any]]]:
    """The field's JSON as a dict; anything unreadable is empty (a bad field must not stop a review)."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def merge(stored: dict, new: dict) -> dict:
    """The lines of `new` added to `stored`. A line already there keeps its moves and loss; its count is the larger."""
    out: dict = {k: {line: dict(entry) for line, entry in lines.items()} for k, lines in stored.items()}
    for key, lines in new.items():
        mine = out.setdefault(key, {})
        for line, entry in lines.items():
            if line not in mine:
                mine[line] = dict(entry)
            else:
                mine[line]["count"] = max(int(mine[line].get("count", 0)), int(entry.get("count", 0)))
    return out


def dumps(lines: dict) -> str:
    return json.dumps(lines, separators=(",", ":"), sort_keys=True)
