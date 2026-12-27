"""Notes from annotated PGN files, against a temporary Anki collection."""

from unittest.mock import patch

import pytest
from knightly_review import collection
from sample import GAME

DATED = """[Event "?"]
[Date "{date}"]
[White "Me"]
[Black "Them"]
[Result "0-1"]

{moves} 0-1
"""


class Synced:
    """A collection that follows a folder of games."""

    def __init__(self, col, folder, card_dir):
        self.col, self.folder, self.card_dir = col, folder, card_dir

    def sync(self, names=("me",), deck="Games", order=None):
        if order is not None:
            collection.new_cards.choose(self.col, order)
        return collection.sync(self.col, self.folder, names, deck, self.card_dir)

    def notes(self):
        return [self.col.get_note(n) for n in self.col.find_notes(f'"note:{collection.MODEL}"')]

    def game(self, name, date, moves):
        (self.folder / f"{name} [lichess-{name}].pgn").write_text(DATED.format(date=date, moves=moves))

    def games(self):
        self.game("old", "2026.01.01", "1. f3 $4 { [%kr loss=30] } e5 2. g4 $6 { [%kr loss=6] } Qh4#")
        self.game("new", "2026.12.01", "1. a3 $6 { [%kr loss=6] } e5 2. h4 $4 { [%kr loss=30] } d5")

    def queue(self):
        """The game and the ply of each card, in the order Anki shows them today."""
        self.col.decks.select(self.col.decks.id("Games"))
        cards = [self.col.get_card(q.card.id) for q in self.col.sched.get_queued_cards(fetch_limit=100).cards]
        return [(c.note()["Key"].removeprefix("lichess-"), c.ord + 1) for c in cards]

    def all_new(self):
        rows = self.col.db.all("select c.nid, c.ord, c.due from cards c where c.type = 0 order by c.due")
        return [(self.col.get_note(n)["Key"].removeprefix("lichess-"), o + 1) for n, o, _ in rows]

    def preset(self, deck="Games"):
        return self.col.decks.config_dict_for_deck_id(self.col.decks.id(deck))


@pytest.fixture
def anki(col, folder, card_dir):
    return Synced(col, folder, card_dir)


@pytest.mark.usefixtures("file")
def test_one_note_per_game_and_one_card_per_mistake_of_mine(anki):
    assert anki.sync().cards == 2
    (note,) = anki.notes()
    assert note["Key"] == "lichess-abc"
    assert sorted(c.ord + 1 for c in note.cards()) == [1, 3]
    assert "Loses 12%." in note["PGN"]


def test_a_blunder_added_after_the_end_gets_no_card(anki, file):
    own = '[White "Me"]\n[Black "Them"]\n[Result "1-0"]\n\n1. f3 $2 e5 2. g3 Nc6'
    file.write_text(own + " { After the game: Win by resignation, 2 moves (1-0). } 3. g4 $4 1-0\n")
    assert anki.sync().cards == 1
    (note,) = anki.notes()
    assert [c.ord + 1 for c in note.cards()] == [1]
    assert "g4" in note["PGN"]  # still there to look at


def test_a_card_made_for_such_a_blunder_before_still_opens(anki, file):
    own = '[White "Me"]\n[Black "Them"]\n[Result "1-0"]\n\n1. f3 $2 e5 2. g3 Nc6'
    file.write_text(own + " 3. g4 $4 1-0\n")
    assert anki.sync().cards == 2  # nothing says where the game ended
    file.write_text(own + " { [%end] } 3. g4 $4 1-0\n")
    anki.sync()
    (note,) = anki.notes()
    assert note["Cards"] == collection.cards_field([1, 5])
    assert sorted(c.ord + 1 for c in note.cards()) == [1, 5]
    assert anki.col.get_empty_cards().notes[:] == []


@pytest.mark.usefixtures("file")
def test_the_other_side_has_no_mistakes(anki):
    assert anki.sync(("them",)).cards == 0
    assert anki.notes() == []


@pytest.mark.usefixtures("file")
def test_someone_elses_game_gets_no_note(anki):
    anki.sync(("nobody",))
    assert anki.notes() == []


@pytest.mark.usefixtures("file")
def test_running_again_changes_nothing(anki):
    anki.sync()
    again = anki.sync()
    assert (again.cards, again.updated) == (0, 0)
    assert len(anki.notes()) == 1


def test_an_edited_file_updates_the_note_and_keeps_its_cards(anki, file):
    anki.sync()
    ids = anki.notes()[0].card_ids()
    file.write_text(GAME.replace("Loses 12%.", "I was asleep <here>."))
    assert anki.sync().updated == 1
    (note,) = anki.notes()
    assert "I was asleep &lt;here&gt;." in note["PGN"]
    assert note.card_ids() == ids


def test_an_undone_removal_is_made_again(anki, file):
    for marks, left in (([3], [1]), ([1, 3], [])):
        text = GAME
        for ply in marks:
            move, nag = {1: ("1. f3", "$2"), 3: ("2. g4", "$4")}[ply]
            assert f"{move} {nag}" in text
            text = text.replace(f"{move} {nag}", f"{move} $1 {{ [%held 20] }}")
        file.write_text(GAME)
        anki.sync()
        assert len(anki.notes()[0].cards()) == 2  # those removed before are back
        file.write_text(text)
        assert anki.sync().removed == len(marks)
        assert [c.ord + 1 for n in anki.notes() for c in n.cards()] == left
        assert anki.col.get_empty_cards().notes == []
        assert anki.sync().removed == 0


def test_a_mark_that_is_missing_for_another_reason_takes_no_card(anki, file):
    anki.sync()
    ids = anki.notes()[0].card_ids()
    for text in (GAME.replace("2. g4 $4", "2. g4"), GAME.replace("$2", "").replace("$4", "")):
        file.write_text(text)  # annotated differently on another computer, or edited
        assert anki.sync().removed == 0
        assert anki.notes()[0].card_ids() == ids


def test_a_removed_file_leaves_its_note(anki, file):
    anki.sync()
    file.unlink()
    anki.sync()
    assert len(anki.notes()) == 1


def test_files_that_are_not_ours_are_ignored(anki, file):
    file.rename(anki.folder / "my repertoire.pgn")
    anki.sync()
    assert anki.notes() == []


@pytest.mark.usefixtures("file")
def test_the_old_note_type_is_left_alone(anki):
    mm = anki.col.models
    old = mm.new("Knightly Review")
    mm.add_field(old, mm.new_field("PGN"))
    t = mm.new_template("Puzzle")
    t["qfmt"], t["afmt"] = "{{PGN}} old", "old"
    mm.add_template(old, t)
    mm.add_dict(old)
    anki.sync()
    assert mm.by_name("Knightly Review")["tmpls"][0]["qfmt"] == "{{PGN}} old"


@pytest.mark.usefixtures("file")
def test_templates_follow_the_addon(anki):
    anki.sync()
    (anki.card_dir / "back.html").write_text("{{cloze:Cards}} {{PGN}} v2")
    anki.sync()
    assert "v2" in anki.col.models.by_name(collection.MODEL)["tmpls"][0]["afmt"]


@pytest.mark.usefixtures("file")
def test_many_new_games_are_added_at_once(anki):
    for i in range(40):  # more than the steps Anki can undo
        (anki.folder / f"game {i} [lichess-n{i}].pgn").write_text(GAME)
    assert anki.sync().cards == 82
    assert len(anki.notes()) == 41


@pytest.mark.usefixtures("file")
def test_an_unchanged_file_is_not_read_again(anki, mocker):
    anki.sync()
    mocker.patch.object(collection, "mistakes", side_effect=AssertionError("read again"))
    anki.sync()


def test_a_mistake_that_holds_takes_its_card_and_leaves_no_empty_one(anki, file):
    anki.sync()
    (note,) = anki.notes()
    third = next(c.id for c in note.cards() if c.ord == 2)
    text = GAME.replace("2. g4 $4", "2. g4 $1")
    out = collection.retire(anki.col, note.id, text, [3])
    assert (out.cards, out.note) == ([third], False)
    (note,) = anki.notes()
    assert [c.ord + 1 for c in note.cards()] == [1]
    assert note["Cards"] == collection.cards_field([1])
    assert "2. g4 $1" in note["PGN"]
    assert anki.col.get_empty_cards().notes == []
    file.write_text(text)  # what the card writes; the next sync brings nothing back
    assert (anki.sync().cards, anki.notes()[0].card_ids()) == (0, note.card_ids())


@pytest.mark.usefixtures("file")
def test_the_last_mistake_takes_the_note(anki):
    anki.sync()
    (note,) = anki.notes()
    ids = note.card_ids()
    out = collection.retire(anki.col, note.id, GAME.replace("$2", "$1").replace("$4", "$1"), [1, 3])
    assert (sorted(out.cards), out.note) == (sorted(ids), True)
    assert anki.notes() == []


@pytest.mark.usefixtures("file")
def test_a_move_without_a_card_only_changes_the_game(anki):
    anki.sync()
    (note,) = anki.notes()
    ids = note.card_ids()
    out = collection.retire(anki.col, note.id, GAME.replace("Qh4#", "Qh4# $1"), [4])
    assert out.cards == []
    assert anki.notes()[0].card_ids() == ids
    assert "Qh4# $1" in anki.notes()[0]["PGN"]
    undo = anki.col.undo_status().undo
    collection.retire(anki.col, note.id, GAME.replace("Qh4#", "Qh4# $3"), [4], filed=True)  # the sync brings it
    assert "Qh4# $3" not in anki.notes()[0]["PGN"]
    assert anki.col.undo_status().undo == undo


# The order of the new cards, as Anki gives them.


def test_the_biggest_of_the_newest_first_and_one_card_of_a_game(anki):
    anki.games()
    anki.sync()
    assert anki.all_new() == [("new", 3), ("new", 1), ("old", 1), ("old", 3)]
    assert anki.queue() == [("new", 3), ("old", 1)]


def test_a_repeated_mistake_comes_once(anki):
    for i in range(3):
        anki.game(f"g{i}", f"2026.12.0{i + 1}", "1. f3 $2 { [%kr loss=12] } e5")
    anki.game("other", "2026.12.03", "1. g4 $4 { [%kr loss=20] } e5")
    anki.sync()
    assert anki.all_new()[:2] == [("g2", 1), ("other", 1)]
    card = anki.col.get_card(anki.col.find_cards("Key:lichess-g2")[0])
    card.type = card.queue = 2
    anki.col.update_card(card)
    anki.sync()
    assert anki.all_new()[0] == ("other", 1)


def test_other_decks_keep_their_preset_and_yours_keeps_your_changes(anki):
    anki.games()
    anki.col.decks.id("Mine")
    default = anki.preset("Mine")
    anki.sync()
    assert anki.preset("Mine") == default
    ours = anki.preset()
    assert ours["id"] != default["id"]
    assert ours["new"]["bury"]
    ours["new"]["bury"], ours["new"]["perDay"] = False, 7
    anki.col.decks.update_config(ours)
    anki.sync()
    assert (anki.preset()["new"]["bury"], anki.preset()["new"]["perDay"]) == (False, 7)


def test_a_deck_that_had_cards_is_told_once(anki):
    anki.games()
    with patch.object(collection.new_cards, "wanted", return_value=False):  # an earlier version
        assert not anki.sync().reordered
    assert anki.queue()[0][1] == 1  # Anki's order: by the move's number
    assert anki.sync().reordered
    assert not anki.sync().reordered
    assert anki.queue()[0] == ("new", 3)


def test_who_turns_it_on_is_not_told(anki):
    anki.games()
    anki.sync(order=False)
    assert not anki.sync(order=True).reordered
    assert anki.queue()[0] == ("new", 3)


def test_one_preset_however_often_the_deck_changes(anki):
    anki.games()
    for i, deck in enumerate(("Games", "Other", "Games", "Third")):
        anki.game(f"g{i}", "2026.12.02", "1. g4 $4 { [%kr loss=20] } e5")
        assert not anki.sync(deck=deck).reordered
    names = [c["name"] for c in anki.col.decks.all_config()]
    assert names.count("Knightly Review") == 1


def test_a_new_user_is_told_nothing(anki):
    anki.games()
    assert not anki.sync().reordered


def test_turned_off_and_on_again(anki):
    anki.games()
    anki.sync(order=False)
    before, places = anki.preset()["id"], anki.all_new()
    anki.sync(order=True)
    ours = anki.preset()["id"]
    anki.sync(order=False)
    assert (anki.preset()["id"], anki.all_new()) == (before, places)
    anki.sync(order=True)
    assert (anki.preset()["id"], anki.queue()[0]) == (ours, ("new", 3))


def test_cards_moved_to_another_deck_or_learned_are_left_alone(anki):
    anki.games()
    anki.sync(order=False)
    moved, learned = (anki.col.find_cards(f"Key:lichess-{k}")[0] for k in ("old", "new"))
    anki.col.set_deck([moved], anki.col.decks.id("Mine"))
    card = anki.col.get_card(learned)
    card.type, card.queue, card.due, card.ivl = 2, 2, 5, 10
    anki.col.update_card(card)
    due = anki.col.get_card(moved).due
    anki.sync(order=True)
    assert (anki.col.get_card(moved).due, anki.col.get_card(learned).due) == (due, 5)


def test_games_of_another_computer_are_ordered_by_the_note(anki, mocker):
    anki.games()
    anki.sync(order=False)
    for f in anki.folder.glob("*.pgn"):
        f.unlink()
    anki.sync(order=True)
    assert anki.queue() == [("new", 3), ("old", 1)]
    mocker.patch.object(collection, "mistakes", side_effect=AssertionError("read again"))
    anki.sync()


def test_a_note_that_can_not_be_read_stops_nothing(anki):
    anki.games()
    anki.sync()
    note = anki.col.get_note(anki.col.find_notes("Key:lichess-old")[0])
    note["PGN"] = note["PGN"].replace("[Result", '[FEN "bad"]<br>[Result')
    anki.col.update_note(note)
    next(anki.folder.glob("old*")).unlink()
    anki.game("more", "2026.12.02", "1. g4 $4 { [%kr loss=39] } e5")
    assert anki.sync().cards == 1
    assert anki.all_new()[0] == ("more", 1)
    assert {k for k, _ in anki.all_new()[-2:]} == {"old"}


def test_another_deck_in_the_settings(anki):
    anki.games()
    anki.sync(order=False)
    before, places = anki.preset()["id"], anki.all_new()
    anki.sync(order=True)
    ours = anki.preset()["id"]
    anki.game("more", "2026.12.02", "1. g4 $4 { [%kr loss=20] } e5")
    anki.sync(deck="Other")
    assert (anki.preset()["id"], anki.preset("Other")["id"]) == (before, ours)
    assert [x for x in anki.all_new() if x[0] != "more"] == places
    anki.sync(deck="Other", order=False)
    assert anki.preset("Other")["id"] == before


def test_a_preset_that_was_deleted_is_made_again(anki):
    anki.games()
    anki.sync()
    anki.sync(order=False)
    anki.col.decks.remove_config(anki.col.get_config("knightlyOrder")["preset"])
    anki.sync(order=True)
    assert anki.preset()["new"]["bury"]
    assert anki.queue()[0] == ("new", 3)


def test_undo_does_not_take_the_preset(anki):
    anki.games()
    anki.sync(order=False)
    anki.sync(order=True)
    while anki.col.undo_status().undo:
        anki.col.undo()
    assert anki.preset()["new"]["bury"]
    anki.sync()
    assert anki.queue()[0] == ("new", 3)


def test_a_learned_card_in_a_filtered_deck_still_counts(anki):
    for i in range(2):
        anki.game(f"g{i}", f"2026.12.0{i + 1}", "1. f3 $2 { [%kr loss=12] } e5")
    anki.sync()
    card = anki.col.get_card(anki.col.find_cards("Key:lichess-g0")[0])
    card.type, card.queue, card.due, card.ivl = 2, 2, 0, 10
    anki.col.update_card(card)
    filtered = anki.col.sched.get_or_create_filtered_deck(0)
    filtered.config.search_terms[0].search = "is:review"
    anki.col.sched.add_or_update_filtered_deck(filtered)
    assert anki.col.get_card(card.id).odid
    anki.sync()
    other = anki.col.get_card(anki.col.find_cards("Key:lichess-g1")[0])
    assert other.due == 900_000


def test_nothing_is_written_when_nothing_changed(anki, mocker):
    anki.games()
    anki.sync()
    mocker.patch.object(anki.col, "update_cards", side_effect=AssertionError("written again"))
    anki.sync()


def test_one_step_to_undo(anki):
    anki.games()
    anki.sync()
    anki.game("more", "2026.12.02", "1. g4 $4 { [%kr loss=20] } e5")
    anki.sync()
    anki.col.undo()
    assert anki.all_new() == [("new", 3), ("new", 1), ("old", 1), ("old", 3)]
