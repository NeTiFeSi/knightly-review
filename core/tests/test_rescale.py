"""Old comments, with Lichess's ratings, on the scale of Chess.com."""

import os
import re
import threading

import pytest
from helpers import logged
from knightly import http, likeness, rescale

HEAD = """[Event "Rated rapid game"]
[Site "https://www.chess.com/game/live/1"]
[Date "2026.06.07"]
[Round "?"]
[White "a"]
[Black "b"]
[Result "1-0"]
[WhiteElo "1212"]
[BlackElo "1133"]
[TimeControl "1800+0"]

"""
# As version 0.4 wrote it: 1212 and 1133 are 1585 and 1527 on Lichess.
OLD = HEAD + (
    "1. f3 $2 { Loses 12%. Best was e4. This mistake is expected from a player rated 1585 (Maia-3: 24% for it, 17% for"
    " e4). Finding a good move here is only expected from about 2000. [%eval -1.0,10] [%kr loss=12 maia=2 p=0.24 why=1] }"
    " ( 1. e4 $5 { Costs nothing, and 51% of replies at 1527 are mistakes. } 1... e5 { Played by 21% at 1527. } )"
    " 1... e5 $3 { The only move. Played by 5% of players rated 1527. My 1585 idea at 1527. } 2. g3 { After the game: Win,"
    " 2 moves (1-0). \u2022 Played (Maia-3, Lichess ratings): you like 1200\u20131800, opponent like 1400\u20132200."
    " \u2022 Opponent rated 79 below you. } 1-0\n"
)


@pytest.fixture
def new():
    return rescale.text(OLD, "chesscom")


@pytest.mark.parametrize(
    "said",
    [
        "expected from a player rated 1212 (",
        "51% of replies at 1133 are mistakes",
        "Played by 21% at 1133.",
        "Played by 5% of players rated 1133.",
        "Opponent rated 79 below you.",
    ],
)
def test_the_ratings_of_the_player_each_sentence_is_about(new, said):
    assert said in new


def test_from_which_rating_a_good_move_is_expected(new):
    assert "only expected from about 1800." in new
    assert "gap=415]" in new  # 2000 - 1585: the order of new cards stays


def test_the_ratings_played_like(new):
    assert "(Maia-3, Chess.com ratings): you like 700–1500, opponent like 1000–2000." in new
    assert likeness.played_like(new) == likeness.played_like(OLD)
    assert likeness.played_like(OLD) == {"you": (1200, 1800), "opponent": (1400, 2200)}


def test_nothing_else_changes(new):
    def rest(text):
        text = re.sub(r"\(Maia-3, \S+ ratings\):[^.]*| gap=\d+| \[%like[^]]*\]", "", text)
        return re.sub(r"((?:rated|% at|replies at|about)) \d{4}", r"\1", text)

    assert rest(new) == rest(OLD)
    assert "My 1585 idea at 1527." in new


def test_once_is_enough(new):
    assert rescale.text(new, "chesscom") is None


def test_a_new_file_in_which_one_rating_is_the_others_on_lichess():
    head = HEAD.replace("1133", "1585")  # 1212 on Lichess is 1585
    assert rescale.text(head + "1. e4 e5 { Played by 21% at 1585. } 1-0\n", "chesscom") is None


def test_other_sites_and_games_that_cannot_be_read_stay(caplog):
    assert rescale.text(OLD, "lichess") is None
    assert rescale.text(OLD.replace("2. g3", "2. Qh7"), "chesscom") is None
    assert logged(caplog) == {"chess.pgn"}


@pytest.mark.parametrize("mine", ["about 1200-1800, I think", "you like 1200–1800, says Maia"])
def test_a_sentence_the_player_changed_is_theirs(mine):
    new = rescale.text(OLD.replace("you like 1200–1800, opponent like 1400–2200", mine), "chesscom")
    assert f"Played (Maia-3, Lichess ratings): {mine}." in new
    assert "[%like" not in new
    assert "a player rated 1212" in new


@pytest.mark.parametrize("more", ['\n[Event "Mine"]\n\n1. d4 { my own analysis } *\n', "\n; my notes\n"])
def test_a_file_with_more_than_the_game_stays(more):
    assert rescale.text(OLD + more, "chesscom") is None


# A folder of games.


@pytest.fixture
def folder(tmp_path):
    for name in ("a [chesscom-1]", "b [chesscom-2]", "c [lichess-1]"):
        (tmp_path / f"{name}.pgn").write_text(OLD, encoding="utf-8")
    return tmp_path


def convert(folder):
    changed, done = rescale.folder(folder, threading.Event())
    return [p.name[0] for p in changed], done


def test_the_files_of_chess_com(folder):
    assert convert(folder) == (["a", "b"], True)
    assert (folder / "c [lichess-1].pgn").read_text(encoding="utf-8") == OLD
    assert convert(folder) == ([], True)
    assert len(os.listdir(folder)) == 3


def test_a_file_in_use_is_left_for_the_next_time(folder, mocker, caplog):
    replace = os.replace

    def busy(tmp, path):
        if path.name.startswith("a"):
            raise PermissionError("in use")
        replace(tmp, path)

    patch = mocker.patch.object(rescale.pgnfiles.os, "replace", busy)
    assert convert(folder) == (["b"], False)
    assert logged(caplog) == {"knightly.rescale"}
    assert len(os.listdir(folder)) == 3
    mocker.stop(patch)
    assert convert(folder) == (["a"], True)


def test_a_file_saved_meanwhile_is_not_overwritten(folder, mocker):
    text = rescale.text

    def edited(pgn, source):
        (folder / "a [chesscom-1].pgn").write_text(OLD + " ", encoding="utf-8")
        return text(pgn, source)

    mocker.patch.object(rescale, "text", edited)
    assert convert(folder) == (["b"], False)


def test_a_file_that_can_never_be_read_does_not_keep_it_from_ending(folder, caplog):
    (folder / "a [chesscom-1].pgn").write_bytes(b"\xff\xfe")
    assert convert(folder) == (["b"], True)
    assert logged(caplog) == {"knightly.rescale"}


def test_a_folder_that_is_not_there(folder):
    assert convert(folder / "gone") == ([], False)


def test_it_can_be_stopped(folder):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(http.Cancelled):
        rescale.folder(folder, cancel)
