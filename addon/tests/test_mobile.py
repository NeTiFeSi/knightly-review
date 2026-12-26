"""The phone's Stockfish and Maia-3 files, against a temporary Anki collection and without the network."""

from __future__ import annotations

import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ADDON = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON))
HAVE_BUILD = (ADDON / "knightly_review" / "vendor" / "knightly").is_dir()

try:
    from anki.collection import Collection
except ImportError:
    Collection = None


@unittest.skipUnless(HAVE_BUILD and Collection, "needs build.py --dev and the anki package")
class MobileTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import mobile

        self.m = mobile
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.folder = self.dir / "mobile"
        self.folder.mkdir()
        for name in mobile.FILES:
            (self.folder / name).write_text(name)
        (self.dir / mobile.SCRIPT).write_text("script")
        self.col = Collection(str(self.dir / "collection.anki2"))
        self.addCleanup(self.col.close)
        self.media = pathlib.Path(self.col.media.dir())

    def sync(self):
        self.m.sync_media(self.col, self.folder, self.dir)
        return sorted(p.name for p in self.media.glob("_kr*"))

    def test_the_files_go_into_the_media_and_come_back_when_removed(self):
        everything = sorted([*self.m.FILES, self.m.SCRIPT])
        self.assertEqual(self.sync(), everything)
        self.col.media.trash_files(["_krg_maia3.onnx"])
        self.assertEqual(self.sync(), everything)

    def test_nothing_until_everything_is_downloaded(self):
        (self.folder / "_krg_ort.wasm").unlink()
        self.assertEqual(self.sync(), [])

    def test_a_new_version_of_the_script_replaces_the_old(self):
        self.sync()
        (self.dir / self.m.SCRIPT).write_text("newer!")
        self.sync()
        self.assertEqual((self.media / self.m.SCRIPT).read_text(), "newer!")

    def test_a_download_that_is_not_the_pinned_file_is_refused(self):
        (self.folder / "_krg_ort.js").unlink()
        response = mock.MagicMock(headers={})
        response.__enter__.return_value = response
        response.iter_content.return_value = [b"something else"]
        with mock.patch.object(self.m.http, "get", return_value=response), self.assertRaises(RuntimeError):
            self.m.download(self.folder)
        self.assertFalse((self.folder / "_krg_ort.js").exists())


if __name__ == "__main__":
    unittest.main()
