"""Maia-3 (CSSLab's Chessformer, github.com/CSSLab/maia3): how likely a player of a given rating is to play each move,
against an opponent of a given rating.

It runs the ONNX export of the 5M model with onnxruntime and numpy; `download` fetches all three. Maia learned from
Lichess games, so ratings are on Lichess's scale.
"""

from __future__ import annotations

import hashlib
import io
import math
import platform
import sys
import threading
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path

import chess

from .. import http

HISTORY = 8  # positions the model sees: the current one and the 7 before it

# The ONNX export of Maia3-5M (the one maia3-js bundles), pinned to a commit, with its checksum.
MODEL_NAME = "maia3_5m.onnx"
MODEL_URL = "https://huggingface.co/cemoss17/maia3-onnx/resolve/2a8295492e802fdea829cc9d30d8ad42fc3c7f72/maia3_5m.onnx"
MODEL_SHA256 = "f7bd01b3e41dceb5e93eb9f4c61e9c4db8b35411effd1d8c984b006cd74bb804"
WHEELS = ("numpy", "onnxruntime")


# ---------------------------------------------------------------- the model's input (maia3/dataset.py, utils.py)


def _all_moves() -> list[str]:
    """The policy's moves: every from-to pair, then the promotions from rank 7 (the board is seen from White)."""
    sq = [chess.square_name(s) for s in chess.SQUARES]
    moves = [a + b for a in sq for b in sq]
    moves += [f"{f}7{t}8{p}" for f in "abcdefgh" for t in "abcdefgh" for p in "qrbn"]
    return moves


MOVES = _all_moves()
INDEX = {m: i for i, m in enumerate(MOVES)}


def _mirror(uci: str) -> str:
    return f"{uci[0]}{9 - int(uci[1])}{uci[2]}{9 - int(uci[3])}{uci[4:]}"


def move_index(board: chess.Board, uci: str) -> int:
    """The policy index of `uci` played on `board` (moves are seen from the side to move)."""
    return INDEX[uci if board.turn == chess.WHITE else _mirror(uci)]


def _board_planes(board: chess.Board) -> list[tuple[int, int]]:
    """(square, channel) of each piece, the board mirrored when Black is to move."""
    b = board if board.turn == chess.WHITE else board.mirror()
    return [(s, p.piece_type - 1 + (0 if p.color == chess.WHITE else 6)) for s, p in b.piece_map().items()]


def encode(history: Sequence[chess.Board]):
    """The (64, 96) input of a position: the last `HISTORY` boards, oldest first, the current one last, padded
    with the oldest one."""
    import numpy as np

    boards = list(history)[-HISTORY:]
    slots = [boards[0]] * (HISTORY - len(boards)) + boards
    out = np.zeros((64, HISTORY * 12), dtype=np.float32)
    for k, b in enumerate(slots):
        for s, c in _board_planes(b):
            out[s, k * 12 + c] = 1.0
    return out


def history_of(board: chess.Board) -> list[chess.Board]:
    """The positions up to `board`'s (oldest first, the current one last), as far as its move stack goes."""
    b = board.copy()
    out = [b.copy(stack=False)]
    while b.move_stack and len(out) < HISTORY:
        b.pop()
        out.append(b.copy(stack=False))
    return out[::-1]


def legal_indices(board: chess.Board) -> list[int]:
    return [move_index(board, m.uci()) for m in board.legal_moves]


# ---------------------------------------------------------------- the backends


class OnnxMaia:
    """The ONNX model with onnxruntime, in this process. `lib`: a folder holding onnxruntime and numpy (the
    downloaded wheels), tried before the ones installed."""

    def __init__(self, model: str, lib: str = "", threads: int = 2):
        if lib and Path(lib).is_dir() and lib not in sys.path:
            sys.path.insert(0, lib)
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, threads)
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
        self.name = "onnx:" + Path(model).name

    def policy(self, board: chess.Board, self_elo: int, oppo_elo: int) -> list[tuple[chess.Move, float]]:
        """The probability of each legal move of `board` for a player rated `self_elo` facing one rated `oppo_elo`,
        most likely first. The model sees the last positions on the board's move stack."""
        import numpy as np

        feed = {
            "tokens": encode(history_of(board))[None],
            "self_elo": np.asarray([self_elo], dtype=np.int64),
            "oppo_elo": np.asarray([oppo_elo], dtype=np.int64),
        }
        logits = self.session.run(["logits_move"], feed)[0][0].astype(np.float64)
        moves = list(board.legal_moves)
        if not moves:
            return []
        z = logits[[move_index(board, m.uci()) for m in moves]]
        p = np.exp(z - z.max())
        p /= p.sum()
        return [(moves[i], float(p[i])) for i in np.argsort(-p, kind="stable")]

    def outcome(self, board: chess.Board, self_elo: int, oppo_elo: int) -> float:
        """White's expected score (0 to 1) at `board` in a game between players of these ratings, the side to move
        rated `self_elo`."""
        import numpy as np

        feed = {
            "tokens": encode(history_of(board))[None],
            "self_elo": np.asarray([self_elo], dtype=np.int64),
            "oppo_elo": np.asarray([oppo_elo], dtype=np.int64),
        }
        z = self.session.run(["logits_value"], feed)[0][0].astype(np.float64)
        p = np.exp(z - z.max())
        _loss, draw, win = p / p.sum()
        score = float(win + draw / 2)
        return score if board.turn == chess.WHITE else 1 - score

    def close(self) -> None:
        self.session = None


def _wheel_tag() -> tuple[str, Callable[[str], bool]]:
    """This Python's wheel tag (cp313) and a test for a wheel file name built for this OS and machine."""
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    machine = platform.machine().lower()
    if sys.platform == "win32":
        arch = "win_arm64" if machine in ("arm64", "aarch64") else "win_amd64"
        return tag, lambda n: n.endswith(f"{arch}.whl")
    if sys.platform == "darwin":
        arch = "arm64" if machine in ("arm64", "aarch64") else "x86_64"
        return tag, lambda n: "macosx" in n and (arch in n or "universal2" in n)
    arch = "aarch64" if machine in ("arm64", "aarch64") else "x86_64"
    return tag, lambda n: "manylinux" in n and n.endswith(f"{arch}.whl")


def _version_key(v: str) -> tuple:
    return tuple(int(p) if p.isdigit() else 0 for p in v.split("."))


def pick_wheel(project: dict, tag: str, fits: Callable[[str], bool]) -> dict | None:
    """The newest release of a PyPI project (its JSON) with a wheel for this Python and OS (no pre-releases)."""
    for version in sorted(project.get("releases", {}), key=_version_key, reverse=True):
        if not all(p.isdigit() for p in version.split(".")):
            continue
        for f in project["releases"][version]:
            n = f["filename"]
            if f"-{tag}-{tag}-" in n and fits(n) and not f.get("yanked"):
                return f
    return None


def _fetch(s, url: str, sha256: str, progress, cancel) -> bytes:
    buf, h = io.BytesIO(), hashlib.sha256()
    with http.get(s, url, stream=True, cancel=cancel, timeout=60) as resp:
        resp.raise_for_status()
        total, done = int(resp.headers.get("Content-Length", 0)), 0
        for chunk in resp.iter_content(1 << 16):
            if cancel is not None and cancel.is_set():
                raise http.Cancelled()
            buf.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if h.hexdigest() != sha256:
        raise RuntimeError(f"checksum mismatch downloading {url.rsplit('/', 1)[-1]}; try again")
    return buf.getvalue()


def download(
    dest: str,
    *,
    progress: Callable[[str, int, int], None] | None = None,
    cancel: threading.Event | None = None,
    session=None,
) -> str:
    """Download the Maia-3 5M model and the onnxruntime and numpy wheels for this Python into `dest` (the model
    there, the libraries in `dest/lib`), check that it runs, and return the model's path. About 66 MB to download,
    150 MB on disk.
    `progress(what, done, total)`."""
    s = session or http.session()
    root = Path(dest)
    lib = root / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    tag, fits = _wheel_tag()
    for name in WHEELS:
        r = http.get(s, f"https://pypi.org/pypi/{name}/json", cancel=cancel)
        r.raise_for_status()
        wheel = pick_wheel(r.json(), tag, fits)
        if wheel is None:
            raise RuntimeError(f"no {name} build for Python {sys.version_info.major}.{sys.version_info.minor} here")
        data = _fetch(s, wheel["url"], wheel["digests"]["sha256"], _named(progress, name), cancel)
        _extract(data, lib)
    model = root / MODEL_NAME
    model.write_bytes(_fetch(s, MODEL_URL, MODEL_SHA256, _named(progress, "Maia-3 model"), cancel))
    probe(str(model))
    return str(model)


def _named(progress, what: str):
    return (lambda done, total: progress(what, done, total)) if progress else None


def _extract(data: bytes, dest: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if name.startswith("/") or ".." in Path(name).parts:
                raise RuntimeError(f"unsafe path in a downloaded wheel: {name}")
        z.extractall(dest)


def probe(model: str) -> None:
    """Raise unless the model runs here: one position, one rating."""
    maia = OnnxMaia(model, str(Path(model).parent / "lib"), threads=1)
    board = chess.Board()
    row = maia.policy(board, 1500, 1500)
    if not (len(row) == 20 and all(math.isfinite(p) for _, p in row)):
        raise RuntimeError("the Maia-3 model gave no usable answer")
