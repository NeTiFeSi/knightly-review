"""Maia-3 (CSSLab's Chessformer models, github.com/CSSLab/maia3): how likely a human of a given rating is to play
each move. Optional, like Stockfish: when it is set up, the rough Elo of a game comes from it (`estimate_elo`);
without it, from the average centipawn loss (gamestats.py).

Two ways to run it:
  - the ONNX export of the 5M model (`MODEL_URL`), with onnxruntime and numpy (`download`, into the add-on's folder:
    the wheels from PyPI for this Python, no torch). Runs in this process (`OnnxMaia`);
  - a Python that has the `maia3` package (torch) installed, any model it knows (`maia_helper.py`, a process of its
    own, `PythonMaia`): for whoever set one up, e.g. to use a GPU.

The Elo of one side of a game: the rating that makes the moves it played most likely (the log-probability of each
played move, summed over the moves, maximised by a golden-section search between `LOW` and `HIGH`).

Maia learned from Lichess games, so its estimates are Lichess ratings: `ratings.of_game` reads one on the scale of
the site and time control a game was played at, `ratings.convert` between any two. Measured on 300 Chess.com games
(ratings ~700–1150): it follows the real rating far better than the ACPL formula (r ≈ 0.34 against ≈ 0). Read on
Chess.com's scale it is still ~+200 high there, and one game is a noisy measure (±250–400).
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import platform
import shutil
import subprocess
import sys
import threading
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path

import chess

from .. import http
from ..model import Game

LOW, HIGH, TOLERANCE = 400, 2800, 50  # the ratings searched, to within TOLERANCE
FROM_PLY = 16  # the moves counted: from here on (the opening is played from memory)
MIN_MOVES = 10  # fewer: no estimate
MAX_MOVES = 40  # more are left out (time)
HISTORY = 8  # positions the model sees: the current one and the 7 before it
CHUNK = 512  # rows per model call

# The ONNX export of Maia3-5M (the one maia3-js bundles), pinned to a commit, with its checksum.
MODEL_NAME = "maia3_5m.onnx"
MODEL_URL = "https://huggingface.co/cemoss17/maia3-onnx/resolve/2a8295492e802fdea829cc9d30d8ad42fc3c7f72/maia3_5m.onnx"
MODEL_SHA256 = "f7bd01b3e41dceb5e93eb9f4c61e9c4db8b35411effd1d8c984b006cd74bb804"
WHEELS = ("numpy", "onnxruntime")
HELPER = Path(__file__).with_name("maia_helper.py")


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


Position = tuple[list[chess.Board], str]  # the boards up to the position (current last), and the move played there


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

    def log_probs(self, positions: list[Position], elos: Sequence[int]) -> list[list[float]]:
        """log p(the played move | rating) for each position, at each of `elos`."""
        import numpy as np

        k = len(elos)
        tokens = np.stack([encode(h) for h, _ in positions])
        masks = np.full((len(positions), len(MOVES)), -np.inf, dtype=np.float32)
        target = np.zeros(len(positions), dtype=np.int64)
        for i, (h, move) in enumerate(positions):
            masks[i, legal_indices(h[-1])] = 0.0
            target[i] = move_index(h[-1], move)
        rows = np.repeat(tokens, k, axis=0)
        ratings = np.tile(np.asarray(elos, dtype=np.int64), len(positions))
        out = np.empty(len(rows), dtype=np.float64)
        for a in range(0, len(rows), CHUNK):
            logits = self.session.run(
                ["logits_move"],
                {"tokens": rows[a : a + CHUNK], "self_elo": ratings[a : a + CHUNK], "oppo_elo": ratings[a : a + CHUNK]},
            )[0].astype(np.float64)
            pos = np.arange(a, a + len(logits)) // k
            logits += masks[pos]
            top = logits.max(axis=1, keepdims=True)
            lse = top[:, 0] + np.log(np.exp(logits - top).sum(axis=1))
            out[a : a + len(logits)] = logits[np.arange(len(logits)), target[pos]] - lse
        return out.reshape(len(positions), k).tolist()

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

    def close(self) -> None:
        self.session = None


class PythonMaia:
    """A Python that has the `maia3` package: `maia_helper.py` runs there, in a process of its own, and answers
    one JSON line per request."""

    def __init__(self, python: str, model: str = "maia3-5m", timeout: float = 600):
        self.proc = subprocess.Popen(
            [python, "-I", str(HELPER), "--model", model],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            **_popen_kwargs(),
        )
        self.timeout = timeout
        self.name = "python:" + model
        self._ask({"ping": True})  # loads the model: fails here when the Python can't run it

    def _ask(self, req: dict) -> dict:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        timer = threading.Timer(self.timeout, self.proc.kill)
        timer.start()
        try:
            line = self.proc.stdout.readline()
        finally:
            timer.cancel()
        if not line:
            raise RuntimeError("the Maia-3 helper stopped (is the maia3 package installed in that Python?)")
        reply = json.loads(line)
        if "error" in reply:
            raise RuntimeError(f"Maia-3 helper: {reply['error']}")
        return reply

    def log_probs(self, positions: list[Position], elos: Sequence[int]) -> list[list[float]]:
        req = {
            "positions": [{"fens": [b.fen() for b in h[-HISTORY:]], "move": m} for h, m in positions],
            "elos": list(elos),
        }
        return self._ask(req)["ll"]

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()


def _popen_kwargs() -> dict:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}  # type: ignore[attr-defined]
    return {}


def open_maia(model: str = "", python: str = "", threads: int = 2):
    """The Maia-3 set up in the settings (`engine.maia_python` wins over `engine.maia_model`), or None. Raises when
    one is set up but can't run."""
    if python:
        return PythonMaia(python)
    if model:
        return OnnxMaia(model, str(Path(model).parent / "lib"), threads)
    return None


# The scripts the maia3 package installs (pip, or a distribution's package): their first line names their Python.
SCRIPTS = ("maia3-uci", "maia3-5m", "maia3-23m", "maia3-79m", "maia3-3m-ablation")
_CHECK = "import importlib.util as u, sys; sys.exit(0 if u.find_spec('maia3') and u.find_spec('torch') else 1)"


def _exe_interpreter(script: str) -> str | None:
    """The Python of a Windows launcher (`maia3-uci.exe`, as pip makes them): the `#!` line pip writes between the
    launcher and the zipped script, else a python.exe beside it (a venv's Scripts) or one folder up (an install's)."""
    try:
        data = Path(script).read_bytes()
    except OSError:
        return None
    zip_start = data.find(b"PK\x03\x04")
    i = data.rfind(b"#!", 0, zip_start if zip_start >= 0 else len(data))
    if i >= 0:
        line = data[i + 2 : data.find(b"\n", i) if b"\n" in data[i:] else len(data)].decode("utf-8", "replace").strip()
        if line.startswith('"'):
            line = line[1:].split('"', 1)[0]
        if line.lower().endswith(("python.exe", "pythonw.exe")):
            return line
    here = Path(script).parent
    for python in (here / "python.exe", here.parent / "python.exe"):
        if python.is_file():
            return str(python)
    return None


def _interpreter(script: str) -> str | None:
    """The Python a script's first line (`#!`) runs it with, as a path ("#!/usr/bin/env python3" looked up)."""
    if script.lower().endswith(".exe"):
        return _exe_interpreter(script)
    try:
        with open(script, "rb") as f:
            first = f.readline(512).decode("utf-8", "replace").strip()
    except OSError:
        return None
    if not first.startswith("#!"):
        return None
    parts = first[2:].split()
    if not parts:
        return None
    if Path(parts[0]).name == "env" and len(parts) > 1:
        return shutil.which(parts[-1])
    return parts[0]


def has_maia3(python: str, timeout: float = 30.0) -> bool:
    """Whether `python` can import maia3 and torch (without loading them: quick)."""
    try:
        r = subprocess.run(
            [python, "-I", "-c", _CHECK], capture_output=True, timeout=timeout, check=False, **_popen_kwargs()
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def find_python() -> str | None:
    """A Python on this computer with the maia3 package, found through the scripts it installs on the PATH (a
    package manager's install, or pip's), else None. Like Stockfish, found when the settings open with none set."""
    seen: set[str] = set()
    for name in SCRIPTS:
        script = shutil.which(name)
        python = _interpreter(script) if script else None
        if python and python not in seen:
            seen.add(python)
            if has_maia3(python):
                return python
    return None


def method(model: str = "", python: str = "") -> str:
    """What gives the Elo estimate: "maia:python", "maia:onnx", or "" (the ACPL formula)."""
    return "maia:python" if python else "maia:onnx" if model else ""


# ---------------------------------------------------------------- the estimate


def positions_of(game: Game, user: bool = True, from_ply: int | None = None) -> list[Position]:
    """The moves of one side of `game` (yours, or the opponent's) from `from_ply` (`FROM_PLY`) on, where it had a
    choice."""
    from_ply = FROM_PLY if from_ply is None else from_ply
    board = chess.Board()
    side = chess.WHITE if game.user_is_white == user else chess.BLACK
    history = [board.copy(stack=False)]
    out: list[Position] = []
    for ply, move in enumerate(game.moves):
        if ply >= from_ply and board.turn == side and board.legal_moves.count() > 1:
            out.append((history[-HISTORY:], move))
        board.push_uci(move)
        history.append(board.copy(stack=False))
    return out


def best_rating(score: Callable[[float], float], low: float = LOW, high: float = HIGH, tol: float = TOLERANCE) -> float:
    """The rating between `low` and `high` where `score` (a log-likelihood, one peak) is highest: golden-section
    search, about ten calls to `score`."""
    g = (math.sqrt(5) - 1) / 2
    a, b = low, high
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = score(c), score(d)
    while b - a > tol:
        if fc >= fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = score(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = score(d)
    return (a + b) / 2


def estimate_elo(game: Game, maia, user: bool = True) -> float | None:
    """The rough Elo of one side of `game`, from its moves (None: fewer than `MIN_MOVES` counted)."""
    pos = positions_of(game, user)[:MAX_MOVES]
    if len(pos) < MIN_MOVES:
        return None
    return best_rating(lambda e: sum(row[0] for row in maia.log_probs(pos, [round(e)])))


# ---------------------------------------------------------------- getting it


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
    (row,) = maia.log_probs([([board], "e2e4")], [1500])
    if not (len(row) == 1 and math.isfinite(row[0]) and row[0] < 0):
        raise RuntimeError("the Maia-3 model gave no usable answer")
