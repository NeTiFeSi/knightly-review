"""The phone's Stockfish and Maia-3 files, against a temporary Anki collection and without the network."""

from pathlib import Path

import pytest
from knightly_review import mobile


@pytest.fixture
def downloads(tmp_path):
    """The folder the files are downloaded to, with all of them."""
    path = tmp_path / "mobile"
    path.mkdir()
    for name in mobile.FILES:
        (path / name).write_text(name)
    (tmp_path / mobile.SCRIPT).write_text("script")
    return path


@pytest.fixture
def sync(col, downloads):
    """Syncs, and gives the names of our files in the media."""

    def run():
        mobile.sync_media(col, downloads, downloads.parent)
        return sorted(p.name for p in Path(col.media.dir()).glob("_kr*"))

    return run


def test_the_files_go_into_the_media_and_come_back_when_removed(col, sync):
    everything = sorted([*mobile.FILES, mobile.SCRIPT])
    assert sync() == everything
    col.media.trash_files(["_krg_maia3.onnx"])
    assert sync() == everything


def test_nothing_until_everything_is_downloaded(downloads, sync):
    (downloads / "_krg_ort.wasm").unlink()
    assert sync() == []


def test_a_new_version_of_the_script_replaces_the_old(col, tmp_path, sync):
    sync()
    (tmp_path / mobile.SCRIPT).write_text("newer!")
    sync()
    assert Path(col.media.dir(), mobile.SCRIPT).read_text() == "newer!"


def test_a_download_that_is_not_the_pinned_file_is_refused(downloads, mocker):
    (downloads / "_krg_ort.js").unlink()
    response = mocker.MagicMock(headers={})
    response.__enter__.return_value = response
    response.iter_content.return_value = [b"something else"]
    mocker.patch.object(mobile.http, "get", return_value=response)
    with pytest.raises(RuntimeError, match="_krg_ort.js"):
        mobile.download(downloads)
    assert not (downloads / "_krg_ort.js").exists()
