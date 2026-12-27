import dataclasses

import chess
import chess.pgn
import pytest
from helpers import read
from knightly import likeness, measure, moveinfo, summary
from knightly.history import History
from knightly.model import Game

MOVES = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"]
DAY = 86400


def game(id="now", end=10 * DAY, white="me", black="rival", result="1-0", **kw):
    kw.setdefault("start_ts", end - 300)
    return Game("lichess", id, "", white, black, white == "me", end, result, list(MOVES), "blitz", **kw)


class Maia:
    def policy(self, board, self_elo, oppo_elo):
        return [(m, 0.05) for m in board.legal_moves]


ANNOTATED = """1. e4 { [%eval 0.3] [%kr loss=0 p=0.6] } e5 { [%eval 0.3] [%kr loss=0 p=0.5] }
2. Qh5 { [%eval 0.0] [%kr loss=3 p=0.1] } Nc6 { [%eval 0.0] [%kr loss=0 p=0.6] }
3. Bc4 { [%eval 0.0] [%kr loss=0 p=0.5] } Nf6 $4 { [%eval #1] [%kr loss=48 p=0.01] } 4. Qxf7# { [%kr loss=0 p=0.9] } 1-0
"""


@pytest.fixture
def pg():
    return read(ANNOTATED)


@pytest.fixture
def now():
    return game(white_elo="1400", black_elo="1540")


@pytest.mark.parametrize(
    ("moves", "plies"), [("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 6. Kh1", 10), ("1. Nf3 Nc6 2. e4 e5", 4)]
)
def test_the_book_ends_at_the_last_position_of_the_opening_table(moves, plies):
    assert summary.book_plies(read(moves)) == plies


def test_after_another_game(pg, now):
    last = game("last", end=10 * DAY - 420, result="0-1", termination="outoftime", white_elo="1450")
    older = game("older", end=10 * DAY - 2000, result="0-1", termination="resign", white_elo="1500")
    lines = " | ".join(summary.before(pg, now, History([older, last, now])))
    assert "2 min after a loss by time." in lines
    assert "Game 3 of this session" in lines
    assert "On a streak of 2 losses." in lines
    assert "Opponent rated 140 above you." in lines
    assert "Rematch of the game before: +0 =0 −2 so far." in lines
    assert "100 below your peak" in lines
    assert "Opening: " in lines
    assert "You had this opening position 2 times before, scoring 0%." in lines


def test_no_times_no_line_about_rest(pg):
    last = game("last", end=9 * DAY, start_ts=0)
    now = game(start_ts=0)
    lines = summary.before(pg, now, History([last, now]))
    assert "The game before was a win by checkmate." in lines
    assert not any("session" in x or "break" in x for x in lines)


def test_after(pg, now):
    lines = " | ".join(summary.after(pg, now, History([]), Maia(), {True: 1400, False: 1540}))
    assert "Win by checkmate, 4 moves (1-0)." in lines
    assert "Turning point: 3... Nf6?? (−48%)." in lines
    assert "The opponent erred badly 1 time; you punished 1." in lines
    assert "unlikely" not in lines


def test_clock(now, pg):
    now.clocks = [180, 180, 170, 175, 100, 172, 98]
    now.clock_start = 180
    lines = " | ".join(summary.after(pg, now, History([]), Maia(), {True: 1400, False: 1540}))
    assert "you used 1:22 (left 1:38)" in lines
    assert "Your longest think: 1:10 on 3. Bc4. It was a good move." in lines


def test_accuracy():
    assert measure.accuracy([0, 0]) == 100
    assert measure.accuracy([0, 0, 40]) < 60


def test_elo_range_is_wide_when_every_rating_explains_the_moves(pg):
    low, high = likeness.elo_range(list(pg.mainline()) * 2, Maia(), 1500)
    assert low <= 1100
    assert high >= 2300


def test_the_ratings_played_like_are_read_back(pg, now, mocker):
    mocker.patch.object(likeness, "elo_range", side_effect=[(1200, 1800), (1400, 2200)])
    summary.add(pg, now, History([]), Maia(), {True: 1400, False: 1540})
    words = moveinfo.words(pg.end().comment)
    assert likeness.played_like(words) == {"you": (1200, 1800), "opponent": (1400, 2200)}
    assert likeness.played_like("I think you like 1200–1800 games.") == {}


def test_the_ratings_played_like_on_the_scale_of_the_site(pg, now, mocker):
    now = dataclasses.replace(now, source="chesscom", time_class="rapid")
    mocker.patch.object(likeness, "elo_range", side_effect=[(1200, 1800), (1400, 2200)])
    summary.add(pg, now, History([]), Maia(), {True: 1400, False: 1540})
    comment = pg.end().comment
    assert "(Maia-3, Chess.com ratings): you like 700–1500, opponent like 1000–2000." in comment
    assert likeness.played_like(comment) == {"you": (1200, 1800), "opponent": (1400, 2200)}


def test_suspicion():
    pg = chess.pgn.Game()
    node = pg
    for uci in ["g1f3", "g8f6", "f3g1", "f6g8"] * 11:
        node = node.add_variation(chess.Move.from_uci(uci))
        node.comment = "[%kr loss=0 p=0.03]"
    mine = [n for n in pg.mainline() if n.parent.turn()]
    text = summary.suspicion(mine, {n.ply(): 2.0 for n in mine})
    assert "22 of 22 moves strong and unlikely" in text
    assert "22 under 3 s, 22 of 22 within 1.5 s" in text
    assert summary.suspicion(mine[:10], {}) == ""


def test_the_comments_go_on_the_last_book_move_and_the_last_move(pg, now):
    summary.add(pg, now, History([]), Maia(), {True: 1400, False: 1540}, lambda g: "Gone.")
    nodes = list(pg.mainline())
    assert "Before the game:" in nodes[4].comment
    assert "[%kr loss=0 p=0.5]" in nodes[4].comment
    assert "After the game:" in nodes[-1].comment
    assert "Gone." in nodes[-1].comment


def test_answers(mocker):
    def ask(source, status_code=200, body=None):
        mocker.patch("knightly.http.get", return_value=mocker.Mock(status_code=status_code, json=lambda: body))
        g = game()
        g.source = source
        return summary.account_status(g, session=object())

    assert "terms of service" in ask("lichess", body={"tosViolation": True})
    assert "is active on Lichess" in ask("lichess", body={})
    assert "fair play" in ask("chesscom", body={"status": "closed:fair_play_violations"})
    assert "no longer exists on Chess.com" in ask("chesscom", 404)
    assert ask("pgn") == ""


def test_moves_added_after_the_end_do_not_count(tmp_path):
    own = "1. e4 { [%kr loss=0] } e5 { After the game: Win by resignation, 2 moves (1-0). [%kr loss=0] }"
    path = tmp_path / "game.pgn"
    path.write_text(own + " 2. Ba6 $4 { [%kr loss=60] } *")
    assert summary._file_accuracy(path, True) == 100
