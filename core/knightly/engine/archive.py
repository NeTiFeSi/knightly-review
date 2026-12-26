"""Unpacking what was downloaded."""

from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path


def extract(archive: Path, dest: Path) -> None:
    """Extract regular files and folders only, refusing paths that escape `dest`."""
    dest = dest.resolve()

    def check(name: str) -> None:
        if not (dest / name).resolve().is_relative_to(dest):
            raise ValueError(f"unsafe path in archive: {name}")

    if archive.suffix in (".zip", ".whl"):
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                check(n)
            z.extractall(dest)
        return
    with tarfile.open(archive) as t:
        members = [m for m in t.getmembers() if m.isfile() or m.isdir()]
        for m in members:
            check(m.name)
        t.extractall(dest, members=members)
