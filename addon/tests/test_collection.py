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
class Base(unittest.TestCase):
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


@unittest.skipUnless(HAVE_BUILD and Collection, "needs build.py --dev and the anki package")
class SyncTest(Base):
    def test_one_note_per_game_and_one_card_per_mistake_of_mine(self):
        self.assertEqual(self.sync().cards, 2)
        (note,) = self.notes()
        self.assertEqual(note["Key"], "lichess-abc")
        self.assertEqual(sorted(c.ord + 1 for c in note.cards()), [1, 3])
        self.assertIn("Loses 12%.", note["PGN"])

    def test_a_blunder_added_after_the_end_gets_no_card(self):
        own = '[White "Me"]\n[Black "Them"]\n[Result "1-0"]\n\n1. f3 $2 e5 2. g3 Nc6'
        self.file.write_text(own + " { After the game: Win by resignation, 2 moves (1-0). } 3. g4 $4 1-0\n")
        self.assertEqual(self.sync().cards, 1)
        (note,) = self.notes()
        self.assertEqual([c.ord + 1 for c in note.cards()], [1])
        self.assertIn("g4", note["PGN"])  # still there to look at

    def test_a_card_made_for_such_a_blunder_before_still_opens(self):
        own = '[White "Me"]\n[Black "Them"]\n[Result "1-0"]\n\n1. f3 $2 e5 2. g3 Nc6'
        self.file.write_text(own + " 3. g4 $4 1-0\n")
        self.assertEqual(self.sync().cards, 2)  # nothing says where the game ended
        self.file.write_text(own + " { [%end] } 3. g4 $4 1-0\n")
        self.sync()
        (note,) = self.notes()
        self.assertEqual(note["Cards"], self.kc.cards_field([1, 5]))
        self.assertEqual(sorted(c.ord + 1 for c in note.cards()), [1, 5])
        self.assertEqual(self.col.get_empty_cards().notes[:], [])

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


GAME = """[Event "?"]
[Date "{date}"]
[White "Me"]
[Black "Them"]
[Result "0-1"]

{moves} 0-1
"""


@unittest.skipUnless(HAVE_BUILD and Collection, "needs build.py --dev and the anki package")
class OrderTest(Base):
    """The order of the new cards, as Anki gives them."""

    def setUp(self):
        super().setUp()
        self.file.unlink()

    def game(self, name, date, moves):
        (self.folder / f"{name} [lichess-{name}].pgn").write_text(GAME.format(date=date, moves=moves))

    def games(self):
        self.game("old", "2026.01.01", "1. f3 $4 { [%kr loss=30] } e5 2. g4 $6 { [%kr loss=6] } Qh4#")
        self.game("new", "2026.12.01", "1. a3 $6 { [%kr loss=6] } e5 2. h4 $4 { [%kr loss=30] } d5")

    def sync(self, names=("me",), deck="Games", order=None):
        if order is not None:
            self.kc.new_cards.choose(self.col, order)
        return self.kc.sync(self.col, self.folder, names, deck, self.card_dir)

    def queue(self):
        """The game and the ply of each card, in the order Anki shows them today."""
        self.col.decks.select(self.col.decks.id("Games"))
        cards = [self.col.get_card(q.card.id) for q in self.col.sched.get_queued_cards(fetch_limit=100).cards]
        return [(c.note()["Key"].removeprefix("lichess-"), c.ord + 1) for c in cards]

    def preset(self, deck="Games"):
        return self.col.decks.config_dict_for_deck_id(self.col.decks.id(deck))

    def all_new(self):
        rows = self.col.db.all("select c.nid, c.ord, c.due from cards c where c.type = 0 order by c.due")
        return [(self.col.get_note(n)["Key"].removeprefix("lichess-"), o + 1) for n, o, _ in rows]

    def test_the_biggest_of_the_newest_first_and_one_card_of_a_game(self):
        self.games()
        self.sync()
        self.assertEqual(self.all_new(), [("new", 3), ("new", 1), ("old", 1), ("old", 3)])
        self.assertEqual(self.queue(), [("new", 3), ("old", 1)])

    def test_a_repeated_mistake_comes_once(self):
        for i in range(3):
            self.game(f"g{i}", f"2026.12.0{i + 1}", "1. f3 $2 { [%kr loss=12] } e5")
        self.game("other", "2026.12.03", "1. g4 $4 { [%kr loss=20] } e5")
        self.sync()
        self.assertEqual(self.all_new()[:2], [("g2", 1), ("other", 1)])
        card = self.col.get_card(self.col.find_cards("Key:lichess-g2")[0])
        card.type = card.queue = 2
        self.col.update_card(card)
        self.sync()
        self.assertEqual(self.all_new()[0], ("other", 1))

    def test_other_decks_keep_their_preset_and_yours_keeps_your_changes(self):
        self.games()
        self.col.decks.id("Mine")
        default = self.preset("Mine")
        self.sync()
        self.assertEqual(self.preset("Mine"), default)
        ours = self.preset()
        self.assertNotEqual(ours["id"], default["id"])
        self.assertTrue(ours["new"]["bury"])
        ours["new"]["bury"], ours["new"]["perDay"] = False, 7
        self.col.decks.update_config(ours)
        self.sync()
        self.assertEqual((self.preset()["new"]["bury"], self.preset()["new"]["perDay"]), (False, 7))

    def test_a_deck_that_had_cards_is_told_once(self):
        self.games()
        with mock.patch.object(self.kc.new_cards, "wanted", return_value=False):  # an earlier version
            self.assertFalse(self.sync().reordered)
        self.assertEqual(self.queue()[0][1], 1)  # Anki's order: by the move's number
        self.assertTrue(self.sync().reordered)
        self.assertFalse(self.sync().reordered)
        self.assertEqual(self.queue()[0], ("new", 3))

    def test_who_turns_it_on_is_not_told(self):
        self.games()
        self.sync(order=False)
        self.assertFalse(self.sync(order=True).reordered)
        self.assertEqual(self.queue()[0], ("new", 3))

    def test_one_preset_however_often_the_deck_changes(self):
        self.games()
        for i, deck in enumerate(("Games", "Other", "Games", "Third")):
            self.game(f"g{i}", "2026.12.02", "1. g4 $4 { [%kr loss=20] } e5")
            self.assertFalse(self.sync(deck=deck).reordered)
        names = [c["name"] for c in self.col.decks.all_config()]
        self.assertEqual(names.count("Knightly Review"), 1)

    def test_a_new_user_is_told_nothing(self):
        self.games()
        self.assertFalse(self.sync().reordered)

    def test_turned_off_and_on_again(self):
        self.games()
        self.sync(order=False)
        before, places = self.preset()["id"], self.all_new()
        self.sync(order=True)
        ours = self.preset()["id"]
        self.sync(order=False)
        self.assertEqual((self.preset()["id"], self.all_new()), (before, places))
        self.sync(order=True)
        self.assertEqual((self.preset()["id"], self.queue()[0]), (ours, ("new", 3)))

    def test_cards_moved_to_another_deck_or_learned_are_left_alone(self):
        self.games()
        self.sync(order=False)
        moved, learned = (self.col.find_cards(f"Key:lichess-{k}")[0] for k in ("old", "new"))
        self.col.set_deck([moved], self.col.decks.id("Mine"))
        card = self.col.get_card(learned)
        card.type, card.queue, card.due, card.ivl = 2, 2, 5, 10
        self.col.update_card(card)
        due = self.col.get_card(moved).due
        self.sync(order=True)
        self.assertEqual((self.col.get_card(moved).due, self.col.get_card(learned).due), (due, 5))

    def test_games_of_another_computer_are_ordered_by_the_note(self):
        self.games()
        self.sync(order=False)
        for f in self.folder.glob("*.pgn"):
            f.unlink()
        self.sync(order=True)
        self.assertEqual(self.queue(), [("new", 3), ("old", 1)])
        with mock.patch.object(self.kc, "mistakes", side_effect=AssertionError("read again")):
            self.sync()

    def test_a_note_that_can_not_be_read_stops_nothing(self):
        self.games()
        self.sync()
        note = self.col.get_note(self.col.find_notes("Key:lichess-old")[0])
        note["PGN"] = note["PGN"].replace("[Result", '[FEN "bad"]<br>[Result')
        self.col.update_note(note)
        next(self.folder.glob("old*")).unlink()
        self.game("more", "2026.12.02", "1. g4 $4 { [%kr loss=39] } e5")
        self.assertEqual(self.sync().cards, 1)
        self.assertEqual(self.all_new()[0], ("more", 1))
        self.assertEqual({k for k, _ in self.all_new()[-2:]}, {"old"})

    def test_another_deck_in_the_settings(self):
        self.games()
        self.sync(order=False)
        before, places = self.preset()["id"], self.all_new()
        self.sync(order=True)
        ours = self.preset()["id"]
        self.game("more", "2026.12.02", "1. g4 $4 { [%kr loss=20] } e5")
        self.sync(deck="Other")
        self.assertEqual((self.preset()["id"], self.preset("Other")["id"]), (before, ours))
        self.assertEqual([x for x in self.all_new() if x[0] != "more"], places)
        self.sync(deck="Other", order=False)
        self.assertEqual(self.preset("Other")["id"], before)

    def test_a_preset_that_was_deleted_is_made_again(self):
        self.games()
        self.sync()
        self.sync(order=False)
        self.col.decks.remove_config(self.col.get_config("knightlyOrder")["preset"])
        self.sync(order=True)
        self.assertTrue(self.preset()["new"]["bury"])
        self.assertEqual(self.queue()[0], ("new", 3))

    def test_undo_does_not_take_the_preset(self):
        self.games()
        self.sync(order=False)
        self.sync(order=True)
        while self.col.undo_status().undo:
            self.col.undo()
        self.assertTrue(self.preset()["new"]["bury"])
        self.sync()
        self.assertEqual(self.queue()[0], ("new", 3))

    def test_a_learned_card_in_a_filtered_deck_still_counts(self):
        for i in range(2):
            self.game(f"g{i}", f"2026.12.0{i + 1}", "1. f3 $2 { [%kr loss=12] } e5")
        self.sync()
        card = self.col.get_card(self.col.find_cards("Key:lichess-g0")[0])
        card.type, card.queue, card.due, card.ivl = 2, 2, 0, 10
        self.col.update_card(card)
        filtered = self.col.sched.get_or_create_filtered_deck(0)
        filtered.config.search_terms[0].search = "is:review"
        self.col.sched.add_or_update_filtered_deck(filtered)
        self.assertTrue(self.col.get_card(card.id).odid)
        self.sync()
        other = self.col.get_card(self.col.find_cards("Key:lichess-g1")[0])
        self.assertEqual(other.due, 900_000)

    def test_nothing_is_written_when_nothing_changed(self):
        self.games()
        self.sync()
        with mock.patch.object(self.col, "update_cards", side_effect=AssertionError("written again")):
            self.sync()

    def test_one_step_to_undo(self):
        self.games()
        self.sync()
        self.game("more", "2026.12.02", "1. g4 $4 { [%kr loss=20] } e5")
        self.sync()
        self.col.undo()
        self.assertEqual(self.all_new(), [("new", 3), ("new", 1), ("old", 1), ("old", 3)])


if __name__ == "__main__":
    unittest.main()
