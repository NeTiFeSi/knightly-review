import chess
from helpers import game, read
from knightly import pgnfiles

# Moves added after a game's last one follow it in the file.


def played(moves):
    text = f"{moves} *"
    found = pgnfiles.read_mainline(text)
    line = pgnfiles.played(read(text))
    assert found.moves == [n.move for n in line]
    assert (len(found.nags), len(found.comments)) == (len(line), len(line))
    return len(line)


def test_at_the_summary():
    text = "1. e4 e5 { Fine. After the game: Win by resignation, 2 moves (1-0). [%kr loss=0] } 2. Nf3 $4 Nc6"
    assert played(text) == 2


def test_at_a_summary_that_another_program_wrapped():
    assert played("1. e4 e5 { After\nthe game: Draw, 2\nmoves (1/2-1/2). } 2. Nf3") == 2


def test_not_where_the_player_writes_the_same_words():
    assert played("1. e4 { After the game: the engine prefers d4 } e5 2. Nf3 Nc6") == 4


def test_at_our_note_before_all_else():
    assert played("1. e4 { [%end] } e5 { After the game: Win by resignation, 2 moves (1-0). } 2. Nf3") == 1


def test_all_count_when_nothing_tells():
    assert played("1. e4 e5 2. Nf3") == 3
    assert played("1. e4 { [%clk 0:03:00] } e5 { [%clk 0:03:00] } 2. Nf3") == 3
    assert played("") == 0


def test_what_turned_out_to_hold_after_it_is_left_out():
    text = "1. e4 { [%held 20] } e5 { [%end] } 2. Nf3 { [%held 20] } *"
    assert pgnfiles.read_mainline(text).held == {0}


# One file per game.


def test_round_trip(tmp_path):
    g = game()
    path = pgnfiles.write(tmp_path, g, pgnfiles.of_game(g))
    found = read(path.read_text())
    assert found.errors == []
    assert [m.uci() for m in found.mainline_moves()] == g.moves
    assert found.next().clock() == 180


def test_an_existing_file_is_never_written_again(tmp_path):
    g = game()
    path = pgnfiles.write(tmp_path, g, pgnfiles.of_game(g))
    path.write_text("my edits")
    assert pgnfiles.write(tmp_path, g, pgnfiles.of_game(g)) is None
    assert path.read_text() == "my edits"


def test_found_by_game_whatever_the_rest_of_the_name(tmp_path):
    (tmp_path / "renamed by me [lichess-abcd1234].pgn").write_text("x")
    assert pgnfiles.write(tmp_path, game(), pgnfiles.of_game(game())) is None


def test_names_are_safe():
    assert "/" not in pgnfiles.name(game(white="../../etc", black="a/b"))


def test_lichess_ratings_as_they_are():
    assert pgnfiles.maia_ratings(game(white_elo="1600", black_elo="1720")) == {chess.WHITE: 1600, chess.BLACK: 1720}


def test_chesscom_ratings_on_lichess_scale():
    r = pgnfiles.maia_ratings(game(source="chesscom", white_elo="500", black_elo="500", time_class="blitz"))
    assert r[chess.WHITE] > 900


def test_missing_ratings():
    assert pgnfiles.maia_ratings(game()) == {chess.WHITE: 1500, chess.BLACK: 1500}
    assert pgnfiles.maia_ratings(game(white_elo="1300"))[chess.BLACK] == 1300
