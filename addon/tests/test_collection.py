"""Notes from annotated PGN files, against a temporary Anki collection."""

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

PGN = """[Event "Rated blitz"]
[White "Me"]
[Black "Them"]
[Result "0-1"]

1. f3 $2 { Loses 12%. } ( 1. e4 $1 ) e5 2. g4 $4 ( 2. Nc3 $1 ) Qh4# 0-1
"""


@unittest.skipUnless(HAVE_BUILD and Collection, "needs build.py --dev and the anki package")
class SyncTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import collection

        self.kc = collection
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.folder = self.dir / "games"
        self.folder.mkdir()
        self.file = self.folder / "2026-12-01 Me - Them [lichess-abc].pgn"
        self.file.write_text(PGN)
        self.col = Collection(str(self.dir / "collection.anki2"))
        self.addCleanup(self.col.close)
        self.card_dir = self.dir / "card"
        self.card_dir.mkdir()
        for name in (collection.BUNDLE, "front.html", "back.html", "style.css"):
            text = "{{cloze:Cards}} {{PGN}}" if name.endswith(".html") else name
            (self.card_dir / name).write_text(text)

    def sync(self, names=("me",)):
        return self.kc.sync(self.col, self.folder, names, "Games", self.card_dir)

    def notes(self):
        return [self.col.get_note(n) for n in self.col.find_notes(f'"note:{self.kc.MODEL}"')]

    def test_one_note_per_game_and_one_card_per_mistake_of_mine(self):
        self.assertEqual(self.sync().cards, 2)
        (note,) = self.notes()
        self.assertEqual(note["Key"], "lichess-abc")
        self.assertEqual(sorted(c.ord + 1 for c in note.cards()), [1, 3])
        self.assertIn("Loses 12%.", note["PGN"])

    def test_the_other_side_has_no_mistakes(self):
        self.assertEqual(self.sync(("them",)).cards, 0)
        self.assertEqual(self.notes(), [])

    def test_someone_elses_game_gets_no_note(self):
        self.sync(("nobody",))
        self.assertEqual(self.notes(), [])

    def test_running_again_changes_nothing(self):
        self.sync()
        again = self.sync()
        self.assertEqual((again.cards, again.updated), (0, 0))
        self.assertEqual(len(self.notes()), 1)

    def test_an_edited_file_updates_the_note_and_keeps_its_cards(self):
        self.sync()
        ids = self.notes()[0].card_ids()
        self.file.write_text(PGN.replace("Loses 12%.", "I was asleep <here>."))
        self.assertEqual(self.sync().updated, 1)
        (note,) = self.notes()
        self.assertIn("I was asleep &lt;here&gt;.", note["PGN"])
        self.assertEqual(note.card_ids(), ids)

    def test_an_undone_removal_is_made_again(self):
        for marks, left in (([3], [1]), ([1, 3], [])):
            text = PGN
            for ply in marks:
                move, nag = {1: ("1. f3", "$2"), 3: ("2. g4", "$4")}[ply]
                self.assertIn(f"{move} {nag}", text)
                text = text.replace(f"{move} {nag}", f"{move} $1 {{ [%held 20] }}")
            self.file.write_text(PGN)
            self.sync()
            self.assertEqual(len(self.notes()[0].cards()), 2)
            self.file.write_text(text)
            self.assertEqual(self.sync().removed, len(marks))
            self.assertEqual([c.ord + 1 for n in self.notes() for c in n.cards()], left)
            self.assertEqual(self.col.get_empty_cards().notes, [])
            self.assertEqual(self.sync().removed, 0)

    def test_a_mark_that_is_missing_for_another_reason_takes_no_card(self):
        self.sync()
        ids = self.notes()[0].card_ids()
        for text in (PGN.replace("2. g4 $4", "2. g4"), PGN.replace("$2", "").replace("$4", "")):
            self.file.write_text(text)  # annotated differently on another computer, or edited
            self.assertEqual(self.sync().removed, 0)
            self.assertEqual(self.notes()[0].card_ids(), ids)

    def test_a_removed_file_leaves_its_note(self):
        self.sync()
        self.file.unlink()
        self.sync()
        self.assertEqual(len(self.notes()), 1)

    def test_files_that_are_not_ours_are_ignored(self):
        self.file.rename(self.folder / "my repertoire.pgn")
        self.sync()
        self.assertEqual(self.notes(), [])

    def test_the_old_note_type_is_left_alone(self):
        mm = self.col.models
        old = mm.new("Knightly Review")
        mm.add_field(old, mm.new_field("PGN"))
        t = mm.new_template("Puzzle")
        t["qfmt"], t["afmt"] = "{{PGN}} old", "old"
        mm.add_template(old, t)
        mm.add_dict(old)
        self.sync()
        self.assertEqual(mm.by_name("Knightly Review")["tmpls"][0]["qfmt"], "{{PGN}} old")

    def test_templates_follow_the_addon(self):
        self.sync()
        (self.card_dir / "back.html").write_text("{{cloze:Cards}} {{PGN}} v2")
        self.sync()
        self.assertIn("v2", self.col.models.by_name(self.kc.MODEL)["tmpls"][0]["afmt"])

    def test_many_new_games_are_added_at_once(self):
        for i in range(40):  # more than the steps Anki can undo
            (self.folder / f"game {i} [lichess-n{i}].pgn").write_text(PGN)
        self.assertEqual(self.sync().cards, 82)
        self.assertEqual(len(self.notes()), 41)

    def test_an_unchanged_file_is_not_read_again(self):
        self.sync()
        with mock.patch.object(self.kc, "mistakes", side_effect=AssertionError("read again")):
            self.sync()

    def test_a_mistake_that_holds_takes_its_card_and_leaves_no_empty_one(self):
        self.sync()
        (note,) = self.notes()
        third = next(c.id for c in note.cards() if c.ord == 2)
        text = PGN.replace("2. g4 $4", "2. g4 $1")
        out = self.kc.retire(self.col, note.id, text, [3])
        self.assertEqual((out.cards, out.note), ([third], False))
        (note,) = self.notes()
        self.assertEqual([c.ord + 1 for c in note.cards()], [1])
        self.assertEqual(note["Cards"], self.kc.cards_field([1]))
        self.assertIn("2. g4 $1", note["PGN"])
        self.assertEqual(self.col.get_empty_cards().notes, [])
        self.file.write_text(text)  # what the card writes; the next sync brings nothing back
        self.assertEqual((self.sync().cards, self.notes()[0].card_ids()), (0, note.card_ids()))

    def test_the_last_mistake_takes_the_note(self):
        self.sync()
        (note,) = self.notes()
        ids = note.card_ids()
        out = self.kc.retire(self.col, note.id, PGN.replace("$2", "$1").replace("$4", "$1"), [1, 3])
        self.assertEqual((sorted(out.cards), out.note), (sorted(ids), True))
        self.assertEqual(self.notes(), [])

    def test_a_move_without_a_card_only_changes_the_game(self):
        self.sync()
        (note,) = self.notes()
        ids = note.card_ids()
        out = self.kc.retire(self.col, note.id, PGN.replace("Qh4#", "Qh4# $1"), [4])
        self.assertEqual(out.cards, [])
        self.assertEqual(self.notes()[0].card_ids(), ids)
        self.assertIn("Qh4# $1", self.notes()[0]["PGN"])
        undo = self.col.undo_status().undo
        self.kc.retire(self.col, note.id, PGN.replace("Qh4#", "Qh4# $3"), [4], filed=True)  # the sync brings it
        self.assertNotIn("Qh4# $3", self.notes()[0]["PGN"])
        self.assertEqual(self.col.undo_status().undo, undo)


if __name__ == "__main__":
    unittest.main()
