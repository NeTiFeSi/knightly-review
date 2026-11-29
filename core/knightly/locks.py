"""Machine-wide locks on shared resources: today, running Stockfish.

Several copies of this code can run on one machine at once (worktrees of the repository with their own
caches, the add-on, a script), and two Stockfish searches at the same time slow each other down and blur any
measurement. The cache's engine lease (engine/broker.py) only covers the processes sharing one cache; this lock
covers every process of the user.

The lock is a kernel file lock (`fcntl.flock`, or `msvcrt.locking` on Windows) on `<name>.lock` in the lock
folder: `$KNIGHTLY_LOCK_DIR`, else `$XDG_RUNTIME_DIR/knightly-review/locks`, else
`~/.cache/knightly-review/locks` (the folder card/e2e/lib/locks.mjs uses for its leases). The kernel frees it
when its process ends, so a crashed holder never leaves it stuck. While held, `<name>.holder.json` says who has
it (`node card/e2e/run.mjs locks` lists it).

Within one process the lock is shared: the first user takes it, the last one gives it back, so the threads of
one process (which coordinate through the engine pool) never wait for each other here.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .http import Cancelled

__all__ = ["STOCKFISH", "hold", "lock_dir"]

STOCKFISH = "stockfish"


def lock_dir() -> Path:
    env = os.environ
    if env.get("KNIGHTLY_LOCK_DIR"):
        d = Path(env["KNIGHTLY_LOCK_DIR"])
    elif env.get("XDG_RUNTIME_DIR"):
        d = Path(env["XDG_RUNTIME_DIR"]) / "knightly-review" / "locks"
    else:
        d = Path.home() / ".cache" / "knightly-review" / "locks"
    d.mkdir(parents=True, exist_ok=True)
    return d


if sys.platform == "win32":
    import msvcrt

    def _try_lock(fd: int) -> bool:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


class _Held:
    """The process's hold on one lock: its file and how many users share it."""

    def __init__(self) -> None:
        self.fd: int | None = None
        self.users = 0
        self.dir: Path | None = None


_held: dict[str, _Held] = {}
_guard = threading.Lock()


def _holder_file(d: Path, name: str) -> Path:
    return d / f"{name}.holder.json"


def _take(name: str, cancel: threading.Event | None, poll: float, on_wait) -> None:
    waited = False
    while True:
        with _guard:
            h = _held.setdefault(name, _Held())
            if h.users:
                h.users += 1
                return
            d = lock_dir()
            fd = os.open(d / f"{name}.lock", os.O_RDWR | os.O_CREAT, 0o600)
            if _try_lock(fd):
                h.fd, h.users, h.dir = fd, 1, d
                info = {"pid": os.getpid(), "cwd": os.getcwd(), "command": " ".join(sys.argv), "since": time.time()}
                try:
                    _holder_file(d, name).write_text(json.dumps(info))
                except OSError:
                    pass
                return
            os.close(fd)
        if not waited:
            waited = True
            if on_wait is not None:
                on_wait(_holder(name))
        if cancel is not None:
            if cancel.wait(poll):
                raise Cancelled()
        else:
            time.sleep(poll)


def _give(name: str) -> None:
    with _guard:
        h = _held.get(name)
        if h is None or not h.users:
            return
        h.users -= 1
        if h.users or h.fd is None:
            return
        try:
            if h.dir is not None:
                _holder_file(h.dir, name).unlink(missing_ok=True)
        except OSError:
            pass
        _unlock(h.fd)
        os.close(h.fd)
        h.fd = None


def _holder(name: str) -> dict:
    try:
        return json.loads(_holder_file(lock_dir(), name).read_text())
    except (OSError, ValueError):
        return {}


@contextmanager
def hold(name: str, cancel: threading.Event | None = None, poll: float = 0.5, on_wait=None) -> Iterator[None]:
    """Hold the machine-wide lock `name` for the block, waiting while another process has it.

    `cancel` (set) stops the wait with `Cancelled`; `on_wait(holder)` is called once if it has to wait, with what
    the holder file says about the other process."""
    _take(name, cancel, poll, on_wait)
    try:
        yield
    finally:
        _give(name)
