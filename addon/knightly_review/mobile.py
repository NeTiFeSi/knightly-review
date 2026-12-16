"""Stockfish and Maia-3 for the cards on phones: the files the card's own analysis runs from, fetched once and kept in
the collection's media, so that syncing takes them to AnkiDroid. Only `anki` imports, no Qt."""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import collection as kc
from .vendor.knightly import http
from .vendor.knightly.engine import maia

log = logging.getLogger(__name__)

_SF = "https://cdn.jsdelivr.net/npm/stockfish@19.0.2/bin/stockfish-19-lite-single"
_ORT = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist/"
# The name in the media folder -> where it comes from, and its SHA-256.
FILES = {
    "_kr_stockfish.js": (_SF + ".js", "2ecba87750dc4dbd47085c1975610980f0cedba87ebab2e47a91f43ba5c3404c"),
    "_kr_stockfish.wasm": (_SF + ".wasm", "ee4f115bdb2d32cadf96cada104a05b5ec257d7ad6f57582190b49bc71f096de"),
    "_kr_ort.js": (_ORT + "ort.wasm.min.js", "b8a78c408c40da65fdc8ba0846f7b2948e92a4c6d6b23cc8e4165e428ad95443"),
    "_kr_ort.mjs": (
        _ORT + "ort-wasm-simd-threaded.mjs",
        "30ed0b5cd1182ede931fea448afb567d4dc705ec957af09f108a2be5f770dac3",
    ),
    "_kr_ort.wasm": (
        _ORT + "ort-wasm-simd-threaded.wasm",
        "4b884c203b0fa48d057be3332c65513ff85aa3c5bddd6946acc0fab7ecda001d",
    ),
    "_kr_maia3.onnx": (maia.MODEL_URL, maia.MODEL_SHA256),
}
SCRIPT = "_kr_mobile.js"  # ours, shipped with the card


def _sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def downloaded(folder: Path) -> bool:
    return all((folder / name).is_file() for name in FILES)


def download(folder: Path, maia_model: str = "", say: Callable[[str], None] = lambda m: None) -> None:
    """Fetch the files that are not in `folder` yet, each checked against its hash. About 39 MB; the model is taken
    from `maia_model` when that is the same file."""
    folder.mkdir(parents=True, exist_ok=True)
    session = http.session()
    for name, (url, wanted) in FILES.items():
        target = folder / name
        if target.is_file():
            continue
        tmp = target.with_name(name + ".tmp")
        if url == maia.MODEL_URL and maia_model and Path(maia_model).is_file() and _sha256(Path(maia_model)) == wanted:
            shutil.copyfile(maia_model, tmp)
        else:
            say(f"Downloading {name}…")
            r = http.get(session, url, timeout=120)
            r.raise_for_status()
            tmp.write_bytes(r.content)
        if _sha256(tmp) != wanted:
            tmp.unlink()
            raise RuntimeError(f"checksum mismatch downloading {name}; try again")
        os.replace(tmp, target)


def sync_media(col: Any, folder: Path, enabled: bool, card_dir: Path = kc.CARD_DIR) -> None:
    """Put the files into the collection's media when `enabled`, and take them out when not."""
    media = Path(col.media.dir())
    names = [*FILES, SCRIPT]
    if not enabled:
        present = [n for n in names if (media / n).exists()]
        if present:
            col.media.trash_files(present)
        return
    if not downloaded(folder):
        return
    for name in names:
        source = (card_dir if name == SCRIPT else folder) / name
        target = media / name
        if target.exists():
            same = target.stat().st_size == source.stat().st_size and (
                name != SCRIPT or target.read_bytes() == source.read_bytes()
            )
            if same:
                continue
            col.media.trash_files([name])
        col.media.write_data(name, source.read_bytes())
