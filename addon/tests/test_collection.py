"""Note type, media and note writes against a throwaway collection (needs the `anki` package and a dev build)."""

from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

ADDON = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON))

try:
    from anki.collection import Collection
except ImportError:  # pragma: no cover
    Collection = None

HAVE_BUILD = (ADDON / "knightly_review" / "vendor" / "knightly").is_dir() and (
    ADDON / "knightly_review" / "card"
).is_dir()


@unittest.skipUnless(Collection and HAVE_BUILD, "needs `anki` and `python3 build.py --dev`")
class CollectionTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import collection as kc

        self.kc = kc
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.col = Collection(str(self.dir / "c.anki2"))
        self.addCleanup(self.col.close)
        self.card_dir = self.dir / "card"
        shutil.copytree(ADDON / "knightly_review" / "card", self.card_dir)

    KEY = "puzzle:5:abcdef123456"

    def spec(self, key=KEY, cards="{{c1::1::1}}", pgn="1. e4 { [%kr 1] } e5 *", tags=("knightly::phase::opening",)):
        from knightly_review.vendor.knightly import notes as kn
        from knightly_review.vendor.knightly.model import NoteSpec

        return NoteSpec(
            key=key, pgn=pgn, cards=cards, notes="n", tags=["knightly", kn.note_key_tag(key), *tags], card_ids={}
        )

    def test_install_is_idempotent_and_keeps_config(self):
        self.set_default_play_out(True)
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).write_bytes(b"engine " + n.encode())
        engines = [f"{n} updated" for n in self.kc.ENGINE_MEDIA]  # the play-out is on by default
        self.assertEqual(
            self.kc.ensure_installed(self.col, self.card_dir), ["_knightly.js updated", "note type created", *engines]
        )
        self.assertEqual(self.kc.ensure_installed(self.col, self.card_dir), [])
        nt = self.col.models.by_name(self.kc.MODEL)
        self.assertEqual([f["name"] for f in nt["flds"]], ["PGN", "Cards", "Notes", "Visits", "Trained", "Judged"])
        # The user saved their own settings; a new build must keep them.
        t = nt["tmpls"][0]
        t["qfmt"] = self.kc.BLOCK_RE.sub("window.KR_CONFIG = { hints: false };", t["qfmt"])
        t["afmt"] = self.kc.BLOCK_RE.sub("window.KR_CONFIG = {\n  acceptNags: [1, 3, 5],\n  hints: true\n};", t["afmt"])
        self.col.models.update_dict(nt)
        (self.card_dir / "front.html").write_text((self.card_dir / "front.html").read_text() + "\n<!-- v2 -->")
        (self.card_dir / "_knightly.js").write_bytes(b"// v2")
        changes = self.kc.ensure_installed(self.col, self.card_dir)
        self.assertEqual(changes, ["_knightly.js updated", "note type updated (your card settings kept)"])
        qfmt = self.col.models.by_name(self.kc.MODEL)["tmpls"][0]["qfmt"]
        self.assertIn("hints: false", qfmt)
        afmt = self.col.models.by_name(self.kc.MODEL)["tmpls"][0]["afmt"]
        self.assertIn("acceptNags: [1, 3, 5, 8],", afmt)  # old default upgraded
        self.assertIn("<!-- v2 -->", qfmt)
        media = pathlib.Path(self.col.media.dir()) / "_knightly.js"
        self.assertEqual(media.read_bytes(), b"// v2")

    def set_default_play_out(self, on):
        """The add-on's templates with their default block's play-out set (the dev build may be older)."""
        a, b = ("playOut: false", "playOut: true") if on else ("playOut: true", "playOut: false")
        for f in self.card_dir.glob("*.html"):
            text = f.read_text(encoding="utf-8")
            if "window.KR_CONFIG = {" in text:
                self.assertIn("playOut: ", text)
                f.write_text(text.replace(a, b), encoding="utf-8")

    def play_out_off_by_default(self):
        self.set_default_play_out(False)

    def test_a_template_with_no_settings_block_keeps_the_defaults_from_before(self):
        fresh = (self.card_dir / "front.html").read_text(encoding="utf-8")
        self.assertIn("afterAnswer: 'grade',", fresh)
        kept = self.kc._keep_config(fresh, "<div>an older template, with no KR_CONFIG block</div>")
        for now, before in self.kc.OLD_DEFAULTS:  # the play-out (#87) and self-grading (#94) off, as before
            self.assertNotIn(now, kept)
            self.assertIn(before, kept)
        self.assertEqual(self.kc._keep_config(fresh, ""), fresh)  # a note type made now: the new defaults

    def test_a_renamed_note_type_gives_its_settings_to_the_new_one(self):
        self.set_default_play_out(True)
        self.kc.ensure_installed(self.col, self.card_dir)
        mm = self.col.models
        nt = mm.by_name(self.kc.MODEL)
        for t in nt["tmpls"]:
            for side in ("qfmt", "afmt"):
                t[side] = t[side].replace("playOut: true", "playOut: false")
        nt["name"] = "My puzzles"
        mm.update_dict(nt)
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).write_bytes(b"engine")
        self.assertFalse(self.kc.new_notes_play_out(self.col, self.card_dir))  # decided as it will be made
        self.kc.ensure_installed(self.col, self.card_dir)
        self.assertIn("playOut: false", mm.by_name(self.kc.MODEL)["tmpls"][0]["afmt"])
        self.assertFalse(self.kc.play_out_on(self.col))

    def test_before_the_note_type_is_made_the_add_on_templates_decide(self):
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).write_bytes(b"engine")
        self.set_default_play_out(True)
        self.assertTrue(self.kc.new_notes_play_out(self.col, self.card_dir))  # the first update grows no trees
        self.set_default_play_out(False)
        self.assertFalse(self.kc.new_notes_play_out(self.col, self.card_dir))

    def test_without_the_engines_the_new_notes_get_trees(self):
        self.set_default_play_out(True)
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).unlink(missing_ok=True)
        self.kc.ensure_installed(self.col, self.card_dir)
        self.assertFalse(self.kc.new_notes_play_out(self.col, self.card_dir))

    def test_a_new_collection_gets_the_engines_at_once(self):
        self.set_default_play_out(True)
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).write_bytes(b"engine " + n.encode())
        self.kc.ensure_installed(self.col, self.card_dir)
        media = pathlib.Path(self.col.media.dir())
        self.assertTrue(all((media / n).exists() for n in self.kc.ENGINE_MEDIA))
        self.assertTrue(self.kc.new_notes_play_out(self.col, self.card_dir))
        (media / "_kr_ort.wasm").unlink()  # gone for a while (a sync, a file replaced): no trees and rebuilds back
        self.assertTrue(self.kc.new_notes_play_out(self.col, self.card_dir))
        self.turn_play_out_off()
        self.assertFalse(self.kc.new_notes_play_out(self.col, self.card_dir))

    def test_the_play_out_engines_go_in_only_when_the_settings_turn_it_on(self):
        self.play_out_off_by_default()
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).write_bytes(b"engine " + n.encode())
        self.kc.ensure_installed(self.col, self.card_dir)
        media = pathlib.Path(self.col.media.dir())
        self.assertFalse(any((media / n).exists() for n in self.kc.ENGINE_MEDIA))
        nt = self.col.models.by_name(self.kc.MODEL)
        for t in nt["tmpls"]:
            for side in ("qfmt", "afmt"):
                t[side] = t[side].replace("playOut: false", "playOut: true")
        self.col.models.update_dict(nt)
        self.assertTrue(self.kc.play_out_on(self.col))
        self.assertEqual(
            self.kc.ensure_engines(self.col, self.card_dir), [n + " updated" for n in self.kc.ENGINE_MEDIA]
        )
        self.assertEqual(self.kc.ensure_installed(self.col, self.card_dir), [])
        self.assertEqual((media / "_kr_ort.wasm").read_bytes(), b"engine _kr_ort.wasm")

    def test_the_engines_are_not_read_again_while_nothing_changed(self):
        self.play_out_off_by_default()
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).write_bytes(b"engine " + n.encode())
        self.kc.ensure_installed(self.col, self.card_dir)
        nt = self.col.models.by_name(self.kc.MODEL)
        for t in nt["tmpls"]:
            for side in ("qfmt", "afmt"):
                t[side] = t[side].replace("playOut: false", "playOut: true")
        self.col.models.update_dict(nt)
        self.assertEqual(len(self.kc.ensure_engines(self.col, self.card_dir)), len(self.kc.ENGINE_MEDIA))
        read = []
        orig = pathlib.Path.read_bytes
        with unittest.mock.patch.object(pathlib.Path, "read_bytes", lambda p: read.append(p.name) or orig(p)):
            self.assertEqual(self.kc.ensure_engines(self.col, self.card_dir), [])
        self.assertEqual(read, [])
        # a new add-on build: that file is compared and written again
        (self.card_dir / "_kr_ort.wasm").write_bytes(b"engine v2")
        self.assertEqual(self.kc.ensure_engines(self.col, self.card_dir), ["_kr_ort.wasm updated"])
        media = pathlib.Path(self.col.media.dir())
        self.assertEqual((media / "_kr_ort.wasm").read_bytes(), b"engine v2")

    def turn_play_out_off(self):
        nt = self.col.models.by_name(self.kc.MODEL)
        for t in nt["tmpls"]:
            for side in ("qfmt", "afmt"):
                t[side] = t[side].replace("playOut: true", "playOut: false")
        self.col.models.update_dict(nt)

    def turn_play_out_on(self):
        nt = self.col.models.by_name(self.kc.MODEL)
        for t in nt["tmpls"]:
            for side in ("qfmt", "afmt"):
                t[side] = t[side].replace("playOut: false", "playOut: true")
        self.col.models.update_dict(nt)

    def test_a_renamed_copy_of_the_note_type_turns_the_play_out_on(self):
        self.play_out_off_by_default()
        # a card saves into its own note type, which may be a copy under another name
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).write_bytes(b"engine " + n.encode())
        self.kc.ensure_installed(self.col, self.card_dir)
        mm = self.col.models
        copy = mm.copy(mm.by_name(self.kc.MODEL), add=False)
        copy["name"] = self.kc.MODEL + "-1a2b3"
        for t in copy["tmpls"]:
            for side in ("qfmt", "afmt"):
                t[side] = t[side].replace("playOut: false", "playOut: true")
        mm.add_dict(copy)
        self.assertTrue(self.kc.play_out_on(self.col))
        self.assertEqual(len(self.kc.ensure_engines(self.col, self.card_dir)), len(self.kc.ENGINE_MEDIA))
        self.assertFalse(
            self.kc.new_notes_play_out(self.col, self.card_dir)
        )  # the update's notes go to MODEL: trees for them
        self.turn_play_out_on()
        self.assertTrue(self.kc.new_notes_play_out(self.col, self.card_dir))

    def test_missing_engines_do_not_stop_the_install(self):
        self.play_out_off_by_default()
        # the outbox installs before it writes its notes: a missing engine file must not stop them
        self.kc.ensure_installed(self.col, self.card_dir)
        self.turn_play_out_on()
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).unlink(missing_ok=True)
        self.kc._engine_errors.clear()
        with self.assertLogs(self.kc.log, "ERROR"):
            changes = self.kc.ensure_installed(self.col, self.card_dir)
        with self.assertNoLogs(self.kc.log, "ERROR"):  # reported once
            self.assertEqual(self.kc.ensure_installed(self.col, self.card_dir), [])
        self.assertEqual(len(changes), 1)
        self.assertIn("play-out engines not in the media", changes[0])

    def test_the_engine_stamps_of_other_profiles_are_kept(self):
        for n in self.kc.ENGINE_MEDIA:
            (self.card_dir / n).write_bytes(b"engine " + n.encode())
        self.kc.ensure_installed(self.col, self.card_dir)
        self.turn_play_out_on()
        other = {"/elsewhere/collection.media": {"_kr_ort.wasm": [1, 2, 3, 4]}}
        (self.card_dir / self.kc.ENGINE_STAMP).write_text(json.dumps(other))
        self.kc.ensure_engines(self.col, self.card_dir)
        stamps = json.loads((self.card_dir / self.kc.ENGINE_STAMP).read_text())
        self.assertEqual(stamps["/elsewhere/collection.media"], other["/elsewhere/collection.media"])
        self.assertEqual(set(stamps[self.col.media.dir()]), set(self.kc.ENGINE_MEDIA))
        self.assertEqual(self.kc.ensure_engines(self.col, self.card_dir), [])

    def test_answer_settings_are_read_and_written_in_every_block(self):
        self.assertIsNone(self.kc.answer_settings(self.col))  # no note type yet
        self.kc.ensure_installed(self.col, self.card_dir)
        self.assertEqual(
            self.kc.answer_settings(self.col), {"acceptNags": [1, 3, 5, 8], "acceptNeutral": False, "strictMate": False}
        )
        values = {"acceptNags": [3, 8, 1], "acceptNeutral": True, "strictMate": True}
        self.assertEqual(self.kc.set_answer_settings(self.col, values), 2)  # front and back
        self.assertEqual(self.kc.answer_settings(self.col), values)
        t = self.col.models.by_name(self.kc.MODEL)["tmpls"][0]
        self.assertIn("intro: 'lastMove'", t["afmt"])  # the other settings are kept
        self.assertEqual(self.kc.set_answer_settings(self.col, values), 0)  # nothing changed
        self.assertEqual(self.kc.set_answer_settings(self.col, {**values, "acceptNags": "x"}), 0)  # not valid

    def test_run_writer_adds_as_it_goes_and_merges_into_one_undo_step(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        w = self.kc.RunWriter(self.col, "Chess::Knightly")
        w.add(self.spec())
        self.assertEqual(self.kc.count_notes(self.col), 1)  # already there before the run ends
        two = self.spec(cards="{{c1::1::1}}\n{{c2::2::1}}", pgn="1. e4 { [%kr 1] } e5 { [%kr 2] } *")
        w.add(two)  # the same note, updated in place
        w.add(self.spec(key="puzzle:6:fedcba654321"))
        self.assertEqual(self.kc.count_notes(self.col), 2)
        w.finish()
        self.assertTrue(w.clean)
        self.assertEqual(self.col.undo_status().undo, self.kc.UNDO_NAME)
        self.col.undo()
        self.assertEqual(self.kc.count_notes(self.col), 0)

    def test_run_writer_does_not_swallow_other_undo_steps(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        w = self.kc.RunWriter(self.col, "K")
        w.add(self.spec())
        other = self.col.new_note(self.col.models.by_name(self.kc.MODEL))
        other["PGN"] = "x"
        self.col.add_note(other, self.col.decks.id("K"))  # the user's own change in between
        w.add(self.spec(key="puzzle:6:fedcba654321"))
        w.finish()
        self.assertFalse(w.clean)
        self.col.undo()  # undoes only the last write
        self.assertEqual(len(self.col.find_notes(f'"note:{self.kc.MODEL}"')), 2)

    def test_the_decks_queue_of_new_cards(self):
        self.assertEqual(self.kc.new_queue(self.col, "K").waiting, 0)  # no deck yet
        self.kc.ensure_installed(self.col, self.card_dir)
        two = self.spec(cards="{{c1::1::1}} {{c2::2::2}}", pgn="1. e4 { [%kr 1] } e5 { [%kr 2] } *")
        self.kc.apply_notes(self.col, [two], "K")
        q = self.kc.new_queue(self.col, "K")
        self.assertEqual((q.per_day, q.studied, q.waiting), (20, 0, 2))  # the default options
        self.col.sched.suspend_cards([self.col.find_cards("")[0]])
        did = self.col.decks.id_for_name("K")
        deck = self.col.decks.get(did)
        deck["newToday"] = [self.col.sched.today, 3]
        deck["newLimit"] = 5
        self.col.decks.save(deck)
        q = self.kc.new_queue(self.col, "K")
        self.assertEqual((q.per_day, q.studied, q.waiting), (5, 3, 1))  # the deck's own limit; a suspended card

    def test_trained_cards_read_the_first_review_and_repeats_are_tagged_once(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        pgn = "1. e4 e5 2. Bc4 {[%kr 1]} (2. Nf3 {[%kr 1]}) 2... Nc6 *"
        self.kc.apply_notes(self.col, [self.spec(pgn=pgn)], "K")
        (c,) = self.kc.trained_cards(self.col)
        self.assertEqual((c.key, c.answer, c.mistake, c.reviewed_at), (self.KEY, "g1f3", "f1c4", None))
        cid = self.col.find_cards(f'"note:{self.kc.MODEL}"')[0]
        self.col.db.execute(
            "INSERT INTO revlog VALUES (?,?,?,?,?,?,?,?,?)", 1700000000000, cid, -1, 3, 1, 0, 0, 1000, 0
        )
        (c,) = self.kc.trained_cards(self.col)
        self.assertEqual(c.reviewed_at, 1700000000.0)
        self.kc.tag_repeated(self.col, {self.KEY})
        self.kc.tag_repeated(self.col, {self.KEY})
        nid = self.col.find_notes(f'"note:{self.kc.MODEL}" "tag:{self.kc.REPEATED_TAG}"')
        self.assertEqual(len(nid), 1)
        # The note's own update keeps the tag (it is not a knightly:: tag).
        self.kc.apply_notes(self.col, [self.spec(pgn=pgn)], "K")
        self.assertTrue(self.col.get_note(nid[0]).has_tag(self.kc.REPEATED_TAG))

    def test_a_card_is_trained_by_its_own_first_review_only(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        pgn = "1. e4 e5 2. Bc4 {[%kr 1]} (2. Nf3 {[%kr 1]}) 2... Nc6 3. Qh5 {[%kr 2]} (3. Bb5 {[%kr 2]}) *"
        two = self.spec(cards="{{c1::1::1}} {{c2::2::1}}", pgn=pgn)
        self.kc.apply_notes(self.col, [two], "K")
        cards = sorted(
            (self.col.get_card(cid) for cid in self.col.find_cards(f'"note:{self.kc.MODEL}"')), key=lambda c: c.ord
        )
        self.assertEqual(len(cards), 2)
        self.col.db.execute(
            "INSERT INTO revlog VALUES (?,?,?,?,?,?,?,?,?)", 1700000000000, cards[1].id, -1, 3, 1, 0, 0, 1000, 0
        )
        got = {c.mistake: c.reviewed_at for c in self.kc.trained_cards(self.col)}
        self.assertEqual(got, {"f1c4": None, "d1h5": 1700000000.0})

    def test_trained_lines_show_on_the_back_and_keep_the_newest(self):
        from knightly_review.vendor.knightly import notes as kn

        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec()], "K")
        self.kc.add_trained_lines(self.col, {self.KEY: [f"Came up again {i}" for i in range(7)]})
        nid = self.col.find_notes(f'"note:{self.kc.MODEL}" "tag:{kn.note_key_tag(self.KEY)}"')[0]
        text = self.col.get_note(nid)["Trained"]
        self.assertEqual(text.split("<br>")[0], "Came up again 2")  # five lines: the newest
        self.assertEqual(text.count("<br>"), 4)
        cid = self.col.find_cards(f"nid:{nid}")[0]
        self.assertIn("kr-trained", self.col.get_card(cid).answer())

    def test_a_profile_writes_card_settings_into_every_block(self):
        from knightly_review.config_block import parse_block

        self.kc.ensure_installed(self.col, self.card_dir)
        self.assertGreater(self.kc.set_card_settings(self.col, {"afterAnswer": "flip", "timed": True}), 0)
        nt = self.col.models.by_name(self.kc.MODEL)
        for t in nt["tmpls"]:
            for side in ("qfmt", "afmt"):
                cfg = parse_block(t[side])
                self.assertEqual((cfg["afterAnswer"], cfg["timed"]), ("flip", True))
        self.assertEqual(self.kc.set_card_settings(self.col, {"afterAnswer": "flip", "timed": True}), 0)  # no change

    def test_a_profile_on_a_new_collection_reaches_the_new_note_type(self):
        # The welcome window installs the note type first (ui.py save), then writes the profile's card settings.
        self.assertIsNone(self.col.models.by_name(self.kc.MODEL))
        self.kc.ensure_installed(self.col, self.card_dir)
        self.assertGreater(self.kc.set_card_settings(self.col, {"afterAnswer": "flip"}), 0)

    def test_the_profile_status_reads_the_card_settings_as_stored(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        stored = self.kc.card_settings(self.col)
        shipped = self.kc.shipped_card_settings(self.card_dir)
        self.assertEqual(stored["afterAnswer"], shipped["afterAnswer"])
        self.kc.set_card_settings(self.col, {"afterAnswer": "flip"})
        self.assertEqual(self.kc.card_settings(self.col)["afterAnswer"], "flip")

    def test_a_dismissed_puzzle_is_suspended_tagged_and_kept_by_updates(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec()], "K")
        nid = self.col.find_notes(f'"note:{self.kc.MODEL}"')[0]
        self.assertTrue(self.kc.dismiss_note(self.col, nid))
        self.assertFalse(self.kc.dismiss_note(self.col, nid))  # already dismissed and suspended: nothing changes
        cid = self.col.find_cards(f"nid:{nid}")[0]
        self.col.sched.unsuspend_cards([cid])  # unsuspended in the browser, then dismissed again: suspended again
        self.assertTrue(self.kc.dismiss_note(self.col, nid))
        self.assertEqual(self.col.get_card(cid).queue, -1)
        self.assertEqual(self.kc.dismissed_keys(self.col), {self.KEY})
        self.assertTrue(all(self.col.get_card(c).queue == -1 for c in self.col.find_cards(f"nid:{nid}")))
        self.kc.apply_notes(self.col, [self.spec()], "K")  # the next update: the tag and the suspension stay
        self.assertEqual(self.kc.dismissed_keys(self.col), {self.KEY})
        self.assertTrue(all(self.col.get_card(c).queue == -1 for c in self.col.find_cards(f"nid:{nid}")))

    def test_apply_adds_then_updates(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec()], "Chess::Knightly")
        self.assertEqual(self.col.card_count(), 1)
        self.assertEqual(self.kc.existing_notes(self.col), {self.KEY: "1. e4 { [%kr 1] } e5 *"})
        two = self.spec(cards="{{c1::1::1}} {{c2::2::2}}", pgn="1. e4 { [%kr 1] } e5 { [%kr 2] } *")
        self.kc.apply_notes(self.col, [two], "Chess::Knightly")
        self.assertEqual(self.col.note_count(), 1)
        self.assertEqual(self.col.card_count(), 2)
        self.assertIn("Chess::Knightly", [d.name for d in self.col.decks.all_names_and_ids()])
        self.assertEqual(self.kc.count_notes(self.col), 1)

    def test_the_sample_puzzles_get_their_own_deck_once_and_no_update_sees_them(self):
        import json

        self.assertFalse(self.kc.has_samples(self.col))
        did = self.kc.add_samples(self.col, card_dir=self.card_dir).id
        samples = json.loads(self.kc.SAMPLES.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(samples), 10)
        self.assertEqual(self.col.decks.name(did), self.kc.SAMPLE_DECK)
        self.assertEqual(self.col.note_count(), len(samples))
        cards = self.col.card_count()
        self.assertGreater(cards, len(samples))  # most are two-card notes
        self.assertTrue(self.kc.has_samples(self.col))
        # the updates' view of the collection leaves them out
        self.assertEqual(self.kc.existing_notes(self.col), {})
        self.assertEqual(self.kc.count_notes(self.col), 0)
        self.assertEqual(self.kc.new_queue(self.col, "").waiting, 0)
        # again: nothing added, and one undo step each time
        self.assertEqual(self.kc.add_samples(self.col, card_dir=self.card_dir).id, did)
        self.assertEqual(self.col.card_count(), cards)
        self.assertEqual(self.col.undo_status().undo, "Knightly Review: sample puzzles")
        # one undo step takes the notes and the deck away
        self.col.undo()
        self.assertEqual(self.col.note_count(), 0)
        self.assertNotIn(self.kc.SAMPLE_DECK, [d.name for d in self.col.decks.all_names_and_ids()])
        for s in samples:  # each a play-out card with its own target
            self.assertIn("[%krt ", s["pgn"])
            self.assertNotIn("bench-", s["pgn"])

    def test_sibling_bury_hint(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        self.assertIsNone(self.kc.sibling_bury_hint(self.col, "KR", 20, 7))  # deck doesn't exist yet
        did = self.col.decks.id("KR")
        conf = self.col.decks.config_dict_for_deck_id(did)
        conf["new"]["bury"] = False
        self.col.decks.update_config(conf)
        self.assertIsNone(self.kc.sibling_bury_hint(self.col, "KR", 20, 7))
        conf["new"]["bury"] = True
        self.col.decks.update_config(conf)
        self.assertIn("20 new cards are in 7 notes", self.kc.sibling_bury_hint(self.col, "KR", 20, 7))
        self.assertIsNone(self.kc.sibling_bury_hint(self.col, "KR", 7, 7))  # one card per note: nothing hidden

    def test_game_note_tags_are_replaced(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec(tags=("knightly::result::loss", "knightly::severity::mistake"))], "K")
        note = self.col.get_note(self.col.find_notes("tag:knightly")[0])
        note.add_tag("my-own")
        self.col.update_note(note)
        self.kc.apply_notes(self.col, [self.spec(tags=("knightly::result::loss", "knightly::severity::blunder"))], "K")
        tags = set(self.col.get_note(note.id).tags)
        self.assertIn("knightly::severity::blunder", tags)
        self.assertNotIn("knightly::severity::mistake", tags)
        self.assertIn("my-own", tags)
        self.assertIn(self.kc.kn.note_key_tag(self.KEY), tags)

    def test_visits_field_is_added_to_an_older_note_type_and_merged_per_card(self):
        import json
        from types import SimpleNamespace

        from knightly_review import _flush_visits, _queue_visits

        self.kc.ensure_installed(self.col, self.card_dir)
        mm = self.col.models
        nt = mm.by_name(self.kc.MODEL)
        mm.remove_field(nt, next(f for f in nt["flds"] if f["name"] == "Visits"))  # an older note type
        mm.update_dict(nt)
        self.assertIn("Visits field added", self.kc.ensure_installed(self.col, self.card_dir))
        self.kc.apply_notes(self.col, [self.spec()], "KR")
        note = self.col.get_note(self.col.find_notes('"note:Knightly Review"')[0])
        card = SimpleNamespace(id=1, note=lambda: self.col.get_note(note.id))
        self.assertEqual(_queue_visits(card, 'k1:1|{"r1":2,"r2":1}'), {"ok": True})
        self.assertEqual(_queue_visits(card, 'k1:1|{"r1":1,"r3":4}'), {"ok": True})  # the larger count wins
        self.assertEqual(_queue_visits(card, 'k2:2|{"r1":9}'), {"ok": True})  # another card of the note
        self.assertEqual(self.col.get_note(note.id)["Visits"], "")  # nothing written before the answer
        self.assertFalse(_flush_visits(self.col, card))  # the last step is not an answer: they stay queued
        self.assertTrue(_flush_visits(self.col, card, answered=False))  # the profile's close
        stored = json.loads(self.col.get_note(note.id)["Visits"])
        self.assertEqual(stored, {"k1:1": {"r1": 2, "r2": 1, "r3": 4}, "k2:2": {"r1": 9}})
        _queue_visits(card, 'k2:2|{"r1":3}')
        self.assertFalse(_flush_visits(self.col, card, answered=False))  # lower counts change nothing
        self.assertFalse(_flush_visits(self.col, card, answered=False))  # nothing queued

    def test_visits_join_the_answer_undo_step(self):
        import json
        from types import SimpleNamespace

        from anki.scheduler.v3 import CardAnswer
        from knightly_review import _flush_visits, _queue_visits

        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec()], "KR")
        before = self.col.undo_status().undo
        c = self.col.get_card(self.col.find_cards('"note:Knightly Review"')[0])
        c.start_timer()
        states = self.col._backend.get_scheduling_states(c.id)
        self.col.sched.answer_card(self.col.sched.build_answer(card=c, states=states, rating=CardAnswer.GOOD))
        answered = self.col.undo_status().undo
        note = lambda: self.col.get_note(c.nid)
        card = SimpleNamespace(id=c.id, note=note)
        _queue_visits(card, 'k1:1|{"r1":1}')
        self.assertTrue(_flush_visits(self.col, card))
        self.assertEqual(json.loads(note()["Visits"]), {"k1:1": {"r1": 1}})
        self.assertEqual(self.col.undo_status().undo, answered)  # still "Answer Card", no step of its own
        self.col.undo()  # undoes the answer and the counts together
        self.assertEqual(self.col.get_card(c.id).reps, 0)
        self.assertEqual(note()["Visits"], "")
        self.assertEqual(self.col.undo_status().undo, before)

    def test_visits_left_queued_are_written_when_the_profile_closes(self):
        import json

        from anki.scheduler.v3 import CardAnswer
        from knightly_review import _flush_all_visits, _flush_visits, _pending_visits, _queue_visits

        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec()], "KR")
        c = self.col.get_card(self.col.find_cards('"note:Knightly Review"')[0])
        c.start_timer()
        states = self.col._backend.get_scheduling_states(c.id)
        self.col.sched.answer_card(self.col.sched.build_answer(card=c, states=states, rating=CardAnswer.GOOD))
        self.kc.apply_notes(self.col, [self.spec(key="puzzle:6:fedcba654321")], "KR")  # another change on top
        top = self.col.undo_status().undo
        _queue_visits(c, 'k1:1|{"r1":1}')
        _queue_visits(SimpleNamespace(id=999999), 'k9:1|{"r1":1}')  # a card deleted since
        self.assertFalse(_flush_visits(self.col, c))  # not merged into someone else's step: still queued
        self.assertEqual(self.col.undo_status().undo, top)
        _flush_all_visits(self.col)
        self.assertEqual(json.loads(self.col.get_note(c.nid)["Visits"]), {"k1:1": {"r1": 1}})
        self.assertEqual(_pending_visits, {})

    def test_a_note_can_keep_its_tags(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec(tags=("knightly::severity::mistake",))], "K")
        again = self.spec(tags=("knightly::severity::blunder",), pgn="1. e4 { [%kr 1] } c5 *")
        again.retag = False
        self.kc.apply_notes(self.col, [again], "K")
        note = self.col.get_note(self.col.find_notes("tag:knightly")[0])
        self.assertIn("knightly::severity::mistake", note.tags)
        self.assertNotIn("knightly::severity::blunder", note.tags)
        self.assertEqual(self.kc.kn.field_to_pgn(note["PGN"]), "1. e4 { [%kr 1] } c5 *")  # the rest is written
        fresh = self.spec(key="puzzle:6:fedcba654321", tags=("knightly::severity::blunder",))
        fresh.retag = False
        self.kc.apply_notes(self.col, [fresh], "K")  # a new note gets its tags anyway
        self.assertIn("knightly::severity::blunder", self.col.get_note(self.kc.note_ids(self.col, [fresh.key])[0]).tags)

    def test_outdated_notes_are_suspended_in_the_runs_undo_step(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec()], "K")
        old = self.col.new_note(self.col.models.by_name(self.kc.MODEL))
        old["PGN"], old["Cards"] = "1. d4 { [%kr 1] } d5 *", "{{c1::1::1}}"
        old.add_tag("knightly")
        self.col.add_note(old, self.col.decks.id("K"))
        w = self.kc.RunWriter(self.col, "K")
        w.add(self.spec(key="puzzle:6:fedcba654321"))
        w.suspend([f"legacy:{old.id}", self.KEY, "puzzle:9:not-in-the-collection"])
        w.suspend([f"legacy:{old.id}"])  # suspended already: nothing more
        w.finish()
        self.assertEqual(w.suspended, 2)
        suspended = set(self.col.find_cards("is:suspended"))
        self.assertEqual(
            suspended,
            set(self.col.find_cards(f"nid:{old.id}"))
            | set(self.col.find_cards(f"tag:{self.kc.kn.note_key_tag(self.KEY)}")),
        )
        self.assertEqual(self.col.undo_status().undo, self.kc.UNDO_NAME)
        self.col.undo()  # one step: the new note and the suspensions
        self.assertEqual(self.col.find_cards("is:suspended"), [])
        self.assertEqual(self.kc.count_notes(self.col), 2)

    def test_suspending_alone_is_an_undo_step(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec()], "K")
        w = self.kc.RunWriter(self.col, "K")
        w.suspend(["puzzle:9:not-in-the-collection"])
        self.assertFalse(w.touched)  # nothing to suspend: no undo step
        w.suspend([self.KEY])
        w.finish()
        self.assertEqual((w.touched, w.suspended), (True, 1))
        self.col.undo()
        self.assertEqual(self.col.find_cards("is:suspended"), [])

    def test_existing_notes_lists_puzzles_by_key_and_older_notes_as_legacy(self):
        self.kc.ensure_installed(self.col, self.card_dir)
        self.kc.apply_notes(self.col, [self.spec()], "Chess::Knightly")
        old = self.col.new_note(self.col.models.by_name(self.kc.MODEL))
        old["PGN"], old["Cards"] = "1. d4 { [%kr 1] } d5 *", "{{c1::1::1}}"
        old.add_tag("knightly")
        old.add_tag("knightly::game::lichess-old1::opening")  # made by an earlier version
        self.col.add_note(old, self.col.decks.id("Chess::Knightly"))
        found = self.kc.existing_notes(self.col)
        self.assertEqual(found[self.KEY], "1. e4 { [%kr 1] } e5 *")
        self.assertEqual(found[f"legacy:{old.id}"], "1. d4 { [%kr 1] } d5 *")
        self.assertEqual(len(found), 2)

    def test_key_from_tags(self):
        self.assertEqual(self.kc.key_from_tags(["x", self.kc.kn.note_key_tag(self.KEY)]), self.KEY)
        self.assertEqual(self.kc.kn.note_key_tag(self.KEY), "knightly::puzzle::005-abcdef123456")
        self.assertIsNone(self.kc.key_from_tags(["knightly"]))
        self.assertIsNone(self.kc.key_from_tags(["knightly::game::chesscom-123::endgame"]))  # an older version's


if __name__ == "__main__":
    unittest.main()
