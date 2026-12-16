"""The settings, as one flat record. The add-on stores them as JSON; unknown keys are ignored."""

from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass, field
from typing import Any

SITES = ("lichess", "chesscom")
SOURCES = (*SITES, "pgn")
DEFAULT_PGN_DIR = "~/Knightly Review"


@dataclass(frozen=True)
class Account:
    """You, on one source. "lichess" or "chesscom": a username there, whose games are downloaded. "pgn": your name as
    the headers of your PGN files write it."""

    source: str
    name: str


@dataclass
class Options:
    accounts: list[Account] = field(default_factory=list)
    pgn_paths: list[str] = field(default_factory=list)  # PGN files with your games, or folders of them
    pgn_dir: str = DEFAULT_PGN_DIR  # where the annotated games are written
    contact_email: str = ""  # sent to Chess.com with each request, as its API asks
    lichess_token: str = ""
    history_days: int = 0  # 0 = all time
    time_classes: list[str] = field(default_factory=lambda: ["blitz", "rapid", "classical", "correspondence"])
    rated_only: bool = False
    stockfish_path: str = ""
    threads: int = 0  # Stockfish's threads; 0 = the CPU cores but one
    hash_mb: int = 0  # Stockfish's hash; 0 = measured on this machine (engine/hash.py)
    depth: int = 12
    maia_model: str = ""  # the Maia-3 ONNX model; onnxruntime and numpy are looked for in lib/ next to it

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> Options:
        names = {f.name for f in dataclasses.fields(cls)}
        kept = {k: v for k, v in (d or {}).items() if k in names}
        accounts, seen = [], set()
        for a in kept.pop("accounts", None) or []:
            source, name = a.get("source", ""), str(a.get("name", "")).strip()
            key = (source, name.lower())
            # "role" is from versions that also followed other players
            if source in SOURCES and name and key not in seen and a.get("role", "me") == "me":
                seen.add(key)
                accounts.append(Account(source, name))
        out = cls(accounts=accounts, **kept)
        out.pgn_dir = out.pgn_dir or DEFAULT_PGN_DIR
        return out

    def engine_threads(self) -> int:
        return self.threads if self.threads > 0 else max(1, (os.cpu_count() or 2) - 1)
