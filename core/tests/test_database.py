import time

import chess
import pytest
from helpers import read
from knightly import database, pgnfiles
from knightly.model import Game
from knightly.options import Account, Options


@pytest.fixture
def opts(tmp_path):
    games = [
        ("me", "a", "1-0", "1. e4 e5 2. Nf3"),
        ("b", "me", "1-0", "1. e4 c5"),
        ("me", "c", "1/2-1/2", "1. d4 d5"),
        ("me", "d", "0-1", "1. Nf3 e5 2. e4"),
    ]
    for i, (white, black, result, moves) in enumerate(games):
        text = f'[White "{white}"]\n[Black "{black}"]\n[Result "{result}"]\n\n{moves} {result}\n'
        (tmp_path / f"game [pgn-{i}].pgn").write_text(text)
    return Options(accounts=[Account("pgn", "me")], pgn_dir=str(tmp_path))


@pytest.fixture
def index(opts):
    return database.build(opts, None)


def test_moves_and_results_are_yours(index):
    out = index.at(chess.Board())
    assert out["games"] == 4
    e4 = out["moves"][0]
    assert (e4["san"], e4["games"], e4["win"], e4["loss"]) == ("e4", 2, 1, 1)


def test_a_position_no_game_reached(index):
    board = chess.Board()
    board.push_san("h4")
    assert index.at(board)["games"] == 0


def test_after_a_move(index):
    board = chess.Board()
    board.push_san("e4")
    assert {m["san"] for m in index.at(board)["moves"]} == {"e5", "c5"}


def test_what_was_added_after_the_end_of_a_game(tmp_path, opts):
    text = '[White "me"]\n[Black "e"]\n[Result "1-0"]\n\n1. h4 h5 { [%end] } 2. h3 1-0\n'
    (tmp_path / "game [pgn-9].pgn").write_text(text)
    index = database.build(opts, None)
    board = chess.Board()
    board.push_san("h4")
    assert index.at(board)["games"] == 1
    board.push_san("h5")
    assert index.at(board)["moves"] == []


def test_an_update_reads_only_the_files_that_changed(tmp_path, index, opts, mocker):
    (tmp_path / "new [pgn-9].pgn").write_text('[White "me"]\n[Black "e"]\n\n1. c4 *\n')
    reads = mocker.spy(pgnfiles, "read_mainline")
    database.update(index, opts, None)
    assert reads.call_count == 1
    assert index.at(chess.Board())["games"] == 5


def test_an_update_follows_deleted_and_edited_files(tmp_path, index, opts):
    (tmp_path / "game [pgn-0].pgn").unlink()
    (tmp_path / "game [pgn-3].pgn").write_text('[White "me"]\n[Black "d"]\n[Result "1-0"]\n\n1. e4 e5 1-0\n')
    database.update(index, opts, None)
    out = index.at(chess.Board())
    assert (out["games"], len(out["list"])) == (3, 3)
    e4 = next(m for m in out["moves"] if m["san"] == "e4")
    assert (e4["games"], e4["win"], e4["loss"]) == (2, 1, 1)
    assert "Nf3" not in {m["san"] for m in out["moves"]}


@pytest.mark.parametrize("head", ["", '[Result "*"]\n'])
def test_a_result_only_after_the_moves(head):
    text = f'[White "me"]\n{head}\n1. e4 e5 1-0\n'
    assert pgnfiles.read_mainline(text).headers["Result"] == "1-0"


def test_the_mainline_is_read_as_the_tree_would_give_it():
    text = (
        '[FEN "4k3/8/8/8/8/8/4P3/4K3 b - - 0 7"]\n[SetUp "1"]\n\n'
        "7... Kd7 $4 ( 7... Ke7 $1 8. e4 $2 ) 8. e3?! { a comment } Kc6 *\n"
    )
    found = pgnfiles.read_mainline(text)
    tree = read(text)
    assert found.moves == list(tree.mainline_moves())
    assert found.nags == [n.nags for n in tree.mainline()]
    assert found.headers.board() == tree.board()


def test_an_update_drops_downloaded_games_older_than_the_look_back(tmp_path, opts, index, cache, mocker):
    now = int(time.time())
    path = tmp_path / "cache.sqlite"
    games = [
        Game("lichess", str(age), "", "me", "x", True, now - age * 86400, "1-0", ["a2a4"], time_class="rapid")
        for age in (1, 25)
    ]
    cache.put_games(games, "me")
    opts.accounts.append(Account("lichess", "me"))
    opts.history_days, opts.time_classes = 30, []
    database.update(index, opts, path)
    assert index.at(chess.Board())["games"] == 6
    mocker.patch("time.time", return_value=now + 10 * 86400)
    database.update(index, opts, path)
    assert index.at(chess.Board())["games"] == 5  # the files stay, whatever their age


def test_a_file_with_a_bad_position_is_skipped(tmp_path, index, opts, caplog):
    for i, head in enumerate(('[FEN "garbage"]\n[SetUp "1"]', '[Variant "Unknown"]')):
        (tmp_path / f"a [pgn-bad{i}].pgn").write_text(f'[White "me"]\n{head}\n\n1. e4 *\n')
    (tmp_path / "z [pgn-9].pgn").write_text('[White "me"]\n\n1. e4 *\n')
    database.update(index, opts, None)
    assert [r.name for r in caplog.records if r.levelname == "ERROR"] == ["knightly.database"] * 2
    assert index.at(chess.Board())["games"] == 5
