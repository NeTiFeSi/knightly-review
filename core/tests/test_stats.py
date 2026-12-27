"""Statistics over annotated games."""

import contextlib
import json
import logging
import sqlite3
import threading
import weakref

import chess
import pytest
from helpers import BLUNDER, SICILIAN, Engine, Maia, annotate, game_from, logged, read
from knightly import likeness, measure, moveinfo, pgnfiles, ratings, stats
from knightly.engine.search import Searcher
from knightly.tree import Annotator


def of(pgn, mine=chess.WHITE):
    s = stats.Stats()
    s.add(read(pgn), mine)
    return only(s)


def only(s):
    """The one time class of `s`."""
    (one,) = s.result()["classes"].values()
    return one


# Your moves and the opponent's.

GAME = "1. e4 { [%kr loss=0] } 1... e5 { [%kr loss=0] } 2. Nf3 $2 { [%kr loss=15] } 2... Nc6 { [%kr loss=1] } *"


def test_split_by_side():
    r = of(GAME)
    assert r["you"]["all"]["errors"] == [50, 1, 2]
    assert r["them"]["all"]["errors"] == [0, 0, 2]
    assert of(GAME, chess.BLACK)["you"] == r["them"]


def test_by_piece_square_and_phase():
    you = of(GAME)["you"]
    assert you["piece:knight"]["errors"] == [100, 1, 1]
    assert you["piece:pawn"]["errors"] == [0, 0, 1]
    assert you["from:g1"] == you["to:f3"]
    assert you["phase:opening"]["errors"] == [50, 1, 2]


def test_accuracy():
    assert of(GAME)["you"]["piece:pawn"]["accuracy"] == [100, 1]


def test_moves_added_there_do_not_count():
    ends = GAME.replace(" *", " { After the game: Win by resignation, 2 moves (1-0). } *").replace("} {", "")
    more = ends.replace(" *", " 3. Ba6 $4 { [%eval -9] [%kr loss=60] } 3... bxa6 { [%kr loss=0] } *")
    assert "Ba6" in more
    assert of(more) == of(ends)
    assert of(ends)["you"]["all"]["errors"] == [50, 1, 2]


def test_bishops_by_square_colour():
    board = chess.Board()
    assert stats.piece(board, chess.Move.from_uci("f1c4")) == "bishop_light"
    assert stats.piece(board, chess.Move.from_uci("c1f4")) == "bishop_dark"


# The piece chosen, and the square.


def choice(move, marks, good):
    return of("1. " + move + " " + marks + " { [%kr loss=1] [%best 0 0 " + good + "] } *")["you"]


def test_a_good_move_with_it_when_others_had_one_too():
    you = choice("Nf3", "$1", "g1f3,e2e4")
    assert you["piece:knight"]["chosen"] == [100, 1, 1]
    assert you["piece:pawn"]["chosen"] == [0, 0, 1]
    assert you["to:f3"]["chosen"] == [100, 1, 1]
    assert you["to:e4"]["chosen"] == [0, 0, 1]


def test_no_choice_when_every_good_move_is_of_that_kind():
    you = choice("e4", "$1", "e2e4,d2d4")
    assert "chosen" not in you["piece:pawn"]
    assert you["to:e4"]["chosen"] == [100, 1, 1]


def test_played_when_it_had_no_good_move():
    you = choice("Nf3", "$2", "e2e4,d2d4")
    assert you["piece:knight"]["anyway"] == [100, 1, 1]
    assert you["piece:knight"]["anyway_error"] == [100, 1, 1]
    assert you["to:h3"]["anyway"] == [0, 0, 1]
    assert "piece:queen" not in you  # it could not move


def test_played_without_error():
    you = choice("Nf3", "", "e2e4,d2d4")
    assert you["piece:knight"]["anyway"] == [100, 1, 1]
    assert you["piece:knight"]["anyway_error"] == [0, 0, 1]


@pytest.mark.parametrize("comment", ["[%kr loss=0] [%best 0 0 -]", "[%kr loss=0]"])
def test_nothing_when_every_move_holds_or_nothing_is_recorded(comment):
    assert "piece:knight" not in of("1. e4 { " + comment + " } *")["you"]


# The moves marked.


def marked(move):
    return of("1. " + move + " *")["you"]["all"]


def test_single_and_brilliant():
    you = marked("e4 $3 { [%kr loss=0 p=0.04] [%best 1 1 e2e4] }")
    assert you["only"] == [100, 1, 1]
    assert you["brilliant"] == [100, 1, 1]
    missed = marked("a3 $2 { [%kr loss=15 p=0.2] [%best 1 0 e2e4] }")
    assert missed["only"] == [0, 0, 1]
    assert "brilliant" not in missed


def test_errors_by_mark():
    you = marked("e4 $4 { [%kr loss=30] }")
    assert (you["blunder"], you["errors"], you["lost"]) == ([100, 1, 1], [100, 1, 1], 30)
    you = marked("e4 $2 { [%kr loss=12] }")
    assert (you["blunder"], you["errors"]) == ([0, 0, 1], [100, 1, 1])


# Mistakes one would not expect.


def errors(played, good, others=""):
    pgn = f"1. a4 $4 {{ [%kr loss=30 p={played}] [%best 0 0 e2e4,d2d4] }} (1. e4 $1 {{ [%kr p={good}] }}) {others} *"
    return of(pgn)["you"]["all"].get("unexpected")


def test_an_error_no_likelier_than_a_good_move():
    assert errors(0.2, 0.3) == [100, 1, 1]
    assert errors(0.2, 0.2) == [100, 1, 1]
    assert errors(0.3, 0.2) == [0, 0, 1]


def test_only_the_good_moves_of_the_variations_count():
    assert errors(0.3, 0.2, "(1. Nf3 { [%kr p=0.9] })") == [0, 0, 1]
    assert errors(0.3, 0.2, "(1. d4 $1 { [%kr p=0.4] })") == [100, 1, 1]


@pytest.mark.parametrize(("picked", "unexpected"), [({"f3": 0.2, "e4": 0.6}, 1), ({"f3": 0.6, "e4": 0.2}, 0)])
def test_as_the_comment_says(picked, unexpected):
    maia = Maia(lambda b: picked if b.fen() == chess.STARTING_FEN else {})
    pg = read("1. f3 *")
    Annotator(Searcher(Engine(BLUNDER, -400), 1), maia, {True: 1500, False: 1400}).annotate(pg, chess.WHITE)
    assert ("wouldn't expect" in pg.variations[0].comment) == bool(unexpected)
    s = stats.Stats()
    s.add(pg, chess.WHITE)
    assert only(s)["you"]["all"]["unexpected"] == [100 * unexpected, unexpected, 1]


# The ratings the moves resemble.

BOTH = likeness.LIKE + " you like 1200–1800, opponent like 1400–2200."
LICHESS, CHESSCOM = "https://lichess.org/abc", "https://www.chess.com/game/1"


def rated(text=BOTH, date="2026.11.30", site=LICHESS, tc="600+0", event="?"):
    head = f'[Event "{event}"]\n[Date "{date}"]\n[Site "{site}"]\n[TimeControl "{tc}"]\n'
    return read(head + f'[WhiteElo "1500"]\n[BlackElo "1400"]\n\n1. e4 e5 {{ {text} }} *')


def ratings_of(*games):
    s = stats.Stats()
    for g in games:
        s.add(g, chess.WHITE)
    r = s.result()
    rated = {k: c["ratings"] for k, c in r["classes"].items() if any(c["ratings"].values())}
    return {"scale": r["scale"], "ratings": rated}


def groups(*games):
    return list(ratings_of(*games)["ratings"])


def test_of_each_side_overall_and_by_month():
    r = ratings_of(rated("It ended. • " + BOTH + " • More."))["ratings"]["rapid"]
    you = {"like": [1500, 1, 300], "rating": [1500, 1]}
    assert r["you"] == {"all": you, "2026.11": you}
    assert r["them"]["all"] == {"like": [1800, 1, 400], "rating": [1400, 1]}
    assert list(ratings_of(rated(date="????.??.??"))["ratings"]["rapid"]["you"]) == ["all"]


def test_the_narrower_range_counts_more():
    wide, narrow = likeness.LIKE + " you like 1000–2000.", likeness.LIKE + " you like 1900–2100."
    r = ratings_of(rated(wide), rated(narrow))["ratings"]["rapid"]
    like, games, margin = r["you"]["all"]["like"]
    assert like > 1950
    assert games == 2
    assert margin < 100


def test_without_an_estimate_or_a_rating_there_is_none():
    assert groups(rated("It ended.")) == []
    r = ratings_of(rated(likeness.LIKE + " opponent like 1400–2200."))["ratings"]["rapid"]
    assert (r["you"], r["them"]["all"]["like"][1]) == ({}, 1)


def test_time_classes_apart_the_most_played_first():
    blitz, rapid = rated(tc="180+2"), rated(tc="600+5")
    r = ratings_of(blitz, rapid, rapid)["ratings"]
    assert {g: r[g]["you"]["all"]["rating"][1] for g in r} == {"rapid": 2, "blitz": 1}
    assert list(r) == ["rapid", "blitz"]


@pytest.mark.parametrize(
    ("site", "tc", "event", "group"),
    [
        (LICHESS, "15+0", "?", "bullet"),
        (LICHESS, "300+5", "?", "rapid"),
        (CHESSCOM, "300+5", "?", "blitz"),
        (LICHESS, "1800+0", "?", "classical"),
        (CHESSCOM, "1800+0", "?", "rapid"),
        (CHESSCOM, "300+5", "Rated rapid game", "rapid"),  # as the site says
        (CHESSCOM, "", "Rated daily game", "daily"),
        (LICHESS, "-", "?", "correspondence"),
        (LICHESS, "", "Club night", "other"),
    ],
)
def test_the_classes_of_each_site(site, tc, event, group):
    assert groups(rated(site=site, tc=tc, event=event)) == [group]


def test_a_game_of_no_site_does_not_choose_the_scale():
    r = ratings_of(rated(site="?"), rated(site="?"), rated(site=CHESSCOM))
    assert r["scale"] == ratings.CHESSCOM
    assert ratings_of(rated(site="?"))["scale"] == ratings.LICHESS


def test_below_the_conversion_table():
    low = rated(likeness.LIKE + " you like 1000–1600.", tc="1800+0")
    low.headers["WhiteElo"] = "900"
    r = ratings_of(low, rated(site=CHESSCOM), rated(site=CHESSCOM))
    assert r["scale"] == ratings.CHESSCOM
    rapid = r["ratings"]["rapid"]["you"]["all"]
    assert rapid["rating"][0] > 1000  # of 1500, 1500 and that one
    assert rapid["like"][0] > 600


def test_a_range_that_is_cut_off_does_not_count_more():
    usual, cut = (likeness.LIKE + f" you like {r}." for r in ("1000–1600", "800–1000"))
    r = ratings_of(*[rated(usual)] * 5, rated(cut))["ratings"]["rapid"]["you"]["all"]
    assert r["like"][0] == round((5 * 1300 + 900) / 6)
    r = ratings_of(rated(usual), rated(likeness.LIKE + " you like 2400–2600."))["ratings"]["rapid"]
    assert r["you"]["all"]["like"][0] == 1900


def test_moves_saved_after_the_last_one():
    pgn = str(rated()).replace(" *", " 2. Nf3 Nc6 *")
    assert ratings_of(read(pgn))["ratings"] == ratings_of(rated())["ratings"]
    assert ratings_of(read(pgn))["ratings"]


def test_on_the_scale_of_the_site_of_most_games():
    for tc, kind in (("600+0", "rapid"), ("300+5", "blitz"), ("60+0", "bullet")):
        r = ratings_of(rated(site=CHESSCOM, tc=tc))
        assert r["scale"] == ratings.CHESSCOM
        you = r["ratings"][kind]["you"]["all"]
        assert you["rating"] == [1500, 1]  # the one the player had
        ends = [ratings.near(e, ratings.LICHESS, ratings.CHESSCOM, kind) for e in (1200, 1800)]
        assert you["like"][0] == pytest.approx(sum(ends) / 2, abs=1)
    r = ratings_of(rated(), rated(), rated(site=CHESSCOM))
    you = r["ratings"]["rapid"]["you"]["all"]
    assert (r["scale"], you["like"][0]) == (ratings.LICHESS, 1500)
    theirs = ratings.convert(1500, ratings.CHESSCOM, ratings.LICHESS, "rapid")
    assert you["rating"] == [round((1500 + 1500 + theirs) / 3), 3]


# Game by game.


def test_the_mean_of_the_games():
    s = stats.Stats()
    for loss in (0, 0, 40):
        s.add(read(f"1. e4 {{ [%kr loss={loss}] }} *"), chess.WHITE)
    you = only(s)["you"]
    mean = round((100 + 100 + measure.accuracy([40])) / 3)
    assert (you["all"]["accuracy"], you["phase:opening"]["accuracy"]) == ([mean, 3], [mean, 3])
    assert you["all"]["lost"] == round(40 / 3, 1)


def test_the_win_chance_lost_is_compared_game_by_game():
    s = stats.Stats()
    for mine, theirs in ((30, 10), (0, 5)):
        s.add(read(f"1. e4 {{ [%kr loss={mine}] }} e5 {{ [%kr loss={theirs}] }} *"), chess.WHITE)
    (one,) = s._classes.values()
    expected = [2, 20 - 5, 20**2 + 5**2, 15]
    assert one.apart == {"phase:opening": expected}
    one.merge(one)
    assert one.apart == {"phase:opening": [2 * x for x in expected]}
    assert only(s)["verdicts"]["phase:opening"]["lost"] is None


# Time.


def test_moves_in_time_trouble():
    r = of(
        '[TimeControl "60+0"]\n\n1. e4 { [%kr loss=0] [%clk 0:00:05] } 1... e5 { [%kr loss=0] [%clk 0:00:40] } '
        "2. Nf3 $2 { [%kr loss=15] [%clk 0:00:04] } 2... Nc6 { [%kr loss=0] [%clk 0:00:30] } *"
    )
    assert (r["you"]["all"]["trouble"], r["them"]["all"]["trouble"]) == ([50, 1, 2], [0, 0, 2])
    assert r["you"]["trouble"]["errors"] == [100, 1, 1]
    assert "trouble" not in r["them"]


def thought(mocker, *seconds, control="600+0"):
    """The groups that White's middlegame moves of so many seconds are in."""
    left, moves = 600.0, ["1. a3 { [%clk 0:10:00] } a6"]
    for i, spent in enumerate(seconds):
        left -= spent
        move, reply = (("Ra2", "Ra7"), ("Ra1", "Ra8"))[i % 2]
        clock = f"{int(left // 60):02}:{left % 60:04.1f}"
        moves.append(f"{i + 2}. {move} {{ [%kr loss=0] [%clk 0:{clock}] }} {reply}")
    mocker.patch.object(measure, "phase", return_value="middlegame")
    return of(f'[TimeControl "{control}"]\n\n{" ".join(moves)} *')


def test_by_the_time_spent(mocker):
    r = thought(mocker, 1, 2.9, 3, 9, 10, 29, 30, 90)
    assert [r["you"][f"think:{i}"]["errors"][2] for i in range(4)] == [2, 2, 2, 2]
    assert r["think"] == (3, 10, 30)


def test_without_clocks_or_in_daily_games_there_is_none():
    assert [k for k in of("1. e4 { [%kr loss=0] } *")["you"] if k.startswith("think")] == []
    assert of('[Event "Rated daily game"]\n\n1. e4 { [%kr loss=0] } *')["think"] is None


def test_what_is_fast_depends_on_the_time_control():
    limits = {tc: of(f'[TimeControl "{tc}"]\n\n1. e4 *')["think"] for tc in ("60+0", "180+0", "900+0", "5400+30")}
    assert limits == {"60+0": (1, 3, 8), "180+0": (2, 5, 15), "900+0": (3, 10, 30), "5400+30": (3, 10, 30)}


# Time classes, results and openings.


def test_apart_and_the_site_s_own():
    lichess = '[Site "https://lichess.org/a"]\n[TimeControl "{}"]\n[Result "1-0"]\n\n1. e4 {{ [%kr loss=0] }} 1-0'
    chesscom = lichess.replace("lichess.org", "www.chess.com")
    s = stats.Stats()
    for pgn, tc in ((lichess, "1800+0"), (chesscom, "900+0"), (chesscom, "900+0"), (chesscom, "180+0")):
        s.add(read(pgn.format(tc)), chess.WHITE)
    r = s.result()["classes"]
    assert {k: c["games"] for k, c in r.items()} == {"rapid": 3, "blitz": 1}  # classical is in rapid
    rapid = r["rapid"]
    assert rapid["results"] == {"white": [3, 0, 0], "black": [0, 0, 0]}
    assert rapid["openings"]["white"] == {"King's Pawn Game": [3, 0, 0]}
    assert rapid["you"]["all"]["errors"] == [0, 0, 3]
    assert rapid["you"]["all"]["accuracy"] == [100, 3]


def test_conversion():
    def one(result, mine=chess.WHITE):
        return of(f'[Result "{result}"]\n\n1. e4 {{ [%eval 6.0] }} 1... e5 {{ [%eval 0.0] }} {result}', mine)

    r = one("1/2-1/2")
    assert (r["you"]["all"]["conversion"], r["thrown"]) == ([0, 0, 1], 0)
    assert "all" not in r["them"]
    assert (one("0-1")["thrown"], one("1-0")["thrown"]) == (1, 0)
    assert one("1-0", chess.BLACK)["them"]["all"]["conversion"] == [100, 1, 1]


def test_by_colour_and_opening():
    pgn = '[Result "1-0"]\n\n1. e4 c5 1-0'
    r = of(pgn)
    assert r["results"] == {"white": [1, 0, 0], "black": [0, 0, 0]}
    assert r["openings"]["white"] == {"Sicilian Defense": [1, 0, 0]}
    assert of(pgn, chess.BLACK)["openings"]["black"] == {"Sicilian Defense": [0, 0, 1]}


def test_the_annotator_records_the_best_move_on_the_games_moves_only():
    annotated = annotate("1. f3 *", BLUNDER)
    found = moveinfo.read_best(annotated.variations[0].comment)
    assert ([m.uci() for m in found.good], found.only) == (["e2e4", "d2d4"], False)
    for alt in annotated.variations[1:]:
        assert moveinfo.read_best(alt.comment) is None


# A folder of games.


def test_only_the_games_of_the_accounts(tmp_path):
    for white in ("Me", "someone"):
        head = f'[White "{white}"]\n[Black "other"]\n\n'
        path = tmp_path / pgnfiles.name(game_from(SICILIAN, white=True, id=white))
        path.write_text(head + "1. e4 { [%kr loss=0] } (1. d4) *\n")
    assert stats.of_folder(tmp_path, ["me"])["games"] == 1


# What is kept from one time to the next.

ONE = '[White "Me"]\n[Black "other"]\n[Site "https://lichess.org/a"]\n[TimeControl "300+3"]\n[Result "1-0"]\n\n'
MOVES = "1. e4 { [%kr loss=0] } e5 { [%kr loss=1.25] } 2. Nf3 $2 { [%kr loss=15.1] } Nc6 { [%kr loss=0.1] } 1-0\n"


class Saved:
    """A folder of three games, and the file that keeps their statistics."""

    def __init__(self, tmp_path, mocker):
        self.folder, self.path = tmp_path / "games", tmp_path / "statistics.sqlite"
        self.folder.mkdir()
        self.of_file = mocker.patch.object(stats, "_of_file", side_effect=stats._of_file)
        for i in range(3):
            self.file(i).write_text(ONE + MOVES)

    def file(self, i):
        return self.folder / f"game [pgn-{i}].pgn"

    def read(self, names=("me",), **kw):
        """The statistics, and how many files were read for them."""
        before = self.of_file.call_count
        out = stats.of_folder(self.folder, names, self.path, **kw)
        return out, self.of_file.call_count - before

    def same(self, out, names=("me",)):
        fresh = stats.of_folder(self.folder, names)
        assert json.loads(json.dumps(out)) == json.loads(json.dumps(fresh))

    def change(self, *statements):
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            for statement in statements:
                db.execute(statement)
            db.commit()


@pytest.fixture
def saved(tmp_path, mocker):
    return Saved(tmp_path, mocker)


def test_only_the_files_that_changed_are_read_again(saved):
    first, read = saved.read()
    assert read == 3
    saved.same(first)
    again, read = saved.read()
    assert read == 0
    saved.same(again)
    saved.file(1).write_text(ONE + MOVES.replace("$2", "$4 { more }"))
    saved.file(3).write_text(ONE + MOVES)
    changed, read = saved.read()
    assert (read, changed["games"]) == (2, 4)
    saved.same(changed)
    saved.file(0).unlink()
    fewer, read = saved.read()
    assert (read, fewer["games"]) == (0, 3)
    saved.same(fewer)


def test_a_game_of_nobody_known_is_not_read_again(saved):
    assert saved.read(["who"])[1] == 3
    saved.file(3).write_text(ONE + MOVES)
    assert saved.read(["who"])[1] == 1


def test_all_are_read_for_other_accounts_and_by_another_version(saved, mocker):
    saved.read()
    out, read = saved.read(["other"])
    assert read == 3
    saved.same(out, ["other"])
    mocker.patch.object(stats, "_version", return_value="new")
    assert saved.read(["other"])[1] == 3


def test_a_damaged_file_is_made_again(saved, caplog):
    saved.path.write_bytes(b"not a database" * 100)
    saved.same(saved.read()[0])
    assert "knightly.statstore" in logged(caplog, logging.WARNING)
    assert saved.read()[1] == 0


def test_what_is_damaged_of_one_game_is_read_again(saved, caplog):
    saved.read()
    saved.change("UPDATE games SET data = x'00' WHERE key = 'pgn-1'", "UPDATE result SET data = x'00'")
    out, read = saved.read()
    assert "knightly.statstore" in logged(caplog, logging.WARNING)
    assert read == 1
    saved.same(out)
    saved.change("DELETE FROM result")
    assert saved.read()[1] == 0


def test_damage_found_only_while_reading(saved, caplog):
    for i in range(3, 40):  # over several pages
        saved.file(i).write_text(ONE + MOVES)
    saved.read()
    saved.change("DELETE FROM result")
    data = bytearray(saved.path.read_bytes())
    for page in range(5 * 4096, len(data), 4096):
        data[page : page + 100] = b"\xff" * 100
    saved.path.write_bytes(data)
    saved.same(saved.read()[0])
    assert "knightly.statstore" in logged(caplog, logging.WARNING)
    saved.change("DELETE FROM result")
    saved.same(saved.read()[0])
    saved.change("DELETE FROM result")
    assert saved.read()[1] == 0


def test_the_games_are_not_all_held_at_once(saved, mocker):
    alive, most, of_file = weakref.WeakSet(), [], stats._of_file

    def one(path, names):
        out = of_file(path, names)
        alive.add(out)
        most.append(len(alive))
        return out

    mocker.patch.object(stats, "_of_file", side_effect=one)
    stats.of_folder(saved.folder, ["me"], saved.path)
    assert max(most) <= 2


def test_without_a_place_to_save(saved, caplog, tmp_path):
    saved.path = tmp_path / "missing" / "statistics.sqlite"
    saved.same(saved.read()[0])
    assert "knightly.statstore" in logged(caplog, logging.WARNING)


def test_a_file_that_cannot_be_read_is_tried_again(saved, caplog):
    saved.file(1).write_bytes(b"\xff\xfe\x00")
    for _ in range(2):
        caplog.clear()
        out = saved.read()[0]
        assert logged(caplog) == {"knightly.stats"}
        assert out["games"] == 2


def test_what_was_read_before_it_was_cancelled_is_kept(saved):
    cancel, seen = threading.Event(), []

    def progress(done, total):
        seen.append((done, total))
        if done == 1:
            cancel.set()

    assert saved.read(progress=progress, cancel=cancel)[0] is None
    assert seen == [(0, 3), (1, 3)]
    assert saved.read()[1] == 1


def test_a_game_as_it_was_before_it_was_saved():
    one = stats.Stats()
    one.add(rated(), chess.WHITE)
    assert only(one)["ratings"]["you"]
    back = stats.Stats.from_json(json.loads(json.dumps(one.to_json())))
    assert back.result() == one.result()
