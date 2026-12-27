"""The tree rules, on a scripted engine and a scripted Maia: no Stockfish, no model."""

import contextlib
import threading
from unittest.mock import Mock

import chess
import chess.engine
import chess.pgn
import pytest
from helpers import BLUNDER, Engine, Maia, annotate, depth, known, read, top
from knightly import comments, explore, moveinfo, nags, pgnfiles
from knightly.engine.search import Searcher
from knightly.http import Cancelled
from knightly.tree import Annotator
from knightly.winpct import Eval

uci = chess.Move.from_uci


def test_blunder_gets_every_good_move_as_a_variation():
    game = annotate("1. f3 *", BLUNDER)
    assert [game.board().san(v.move) for v in game.variations] == ["f3", "e4", "d4"]
    assert game.variations[0].nags == {nags.BLUNDER}
    assert all(v.nags == {nags.GOOD} for v in game.variations[1:])


def test_a_good_move_gets_no_variations():
    game = annotate("1. e4 *", BLUNDER)
    assert len(game.variations) == 1
    assert game.variations[0].nags == {nags.GOOD}


def test_no_mark_when_every_move_holds():
    game = annotate("1. e4 *", {}, default=0)
    assert game.variations[0].nags == set()


def test_every_move_has_an_eval():
    game = annotate("1. f3 *", BLUNDER)
    stack = list(game.variations)
    while stack:
        n = stack.pop()
        assert "[%eval" in n.comment
        stack += n.variations


def test_comment():
    game = annotate("1. f3 *", BLUNDER)
    assert "Best was e4" in game.variations[0].comment


def test_clock_is_kept():
    game = annotate("1. f3 { [%clk 0:02:59] } *", BLUNDER)
    assert game.variations[0].clock() == 179


def test_only():
    game = annotate("1. e4 *", {"e4": 30}, Maia(lambda b: {"e4": 0.5} if b.fen() == chess.STARTING_FEN else {}))
    assert game.variations[0].nags == {nags.ONLY}


def test_brilliant():
    maia = Maia(lambda b: {"a3": 0.95} if b.fen() == chess.STARTING_FEN else {})
    game = annotate("1. e4 *", {"e4": 30}, maia)
    assert game.variations[0].nags == {nags.BRILLIANT}


def test_interesting():
    def pick(board):
        if board.fen() == chess.STARTING_FEN:
            return {"e4": 0.5}
        return {"f6": 0.7, "e5": 0.3} if len(board.move_stack) == 1 else {}

    game = annotate("1. e4 *", {"e4": 0, "d4": 0, "e4 e5": 0, "e4 f6": -500}, Maia(pick), default=-30)
    assert game.variations[0].nags == {nags.INTERESTING}


def test_delayed_mate():
    game = annotate("1. e4 *", {"d4": chess.engine.Mate(3), "e4": chess.engine.Mate(5)})
    main, alt = game.variations[:2]
    assert main.nags == {nags.DUBIOUS}
    assert main.comment.split(" [%eval")[0] == "Mates in 5; d4 mates in 3."
    assert game.board().san(alt.move) == "d4"


def test_the_best_move_gets_the_likeliest_reply_and_nothing_more():
    def pick(board):
        return {"e5": 0.5, "c5": 0.35} if len(board.move_stack) == 1 else top(1)(board)

    game = annotate("1. f3 *", BLUNDER, Maia(pick))
    e4 = game.variations[1]
    assert [e4.board().san(v.move) for v in e4.variations] == ["e5"]
    assert "Played by 50% at 1400." in e4.variations[0].comment
    assert depth(e4) == 1


def test_the_other_good_moves_are_leaves():
    table = {m: 30 for m in ("e4", "d4", "c4", "Nf3", "g3", "b3")} | {"f3": -300}
    game = annotate("1. f3 *", table)
    alts = game.variations[1:]
    assert len(alts) == 6
    assert sorted(depth(alt) for alt in alts) == [0, 0, 0, 0, 0, 1]


def test_mate_on_the_board_ends_the_line():
    fen = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
    table = {"Ra8#": chess.engine.Mate(1), "Kf1": 0}
    game = annotate(f'[SetUp "1"]\n[FEN "{fen}"]\n\n1. Kf1 *', table, default=0)
    mate = game.variation(game.board().parse_san("Ra8#"))
    assert mate.variations == []


# Moves asked for in review.


def tree(*engine):
    return Annotator(Searcher(Engine(*engine), 1), Maia(top(2)), {True: 1500, False: 1500})


@pytest.fixture
def annotator():
    return tree({"e4 e5": 0}, -400)


@pytest.fixture
def node():
    return read("1. e4 *").variations[0]


def sans(node):
    return [node.board().san(v.move) for v in node.variations]


def test_a_move(annotator, node):
    child = annotator.add_move(node, uci("f7f6"))
    assert sans(node) == ["f6"]
    assert "[%eval" in child.comment
    assert annotator.add_move(node, uci("f7f6")) is child


def test_best(annotator, node):
    annotator.add_best(node)
    assert sans(node) == ["e5"]
    assert node.variations[0].nags


def test_replies(annotator, node):
    annotator.add_replies(node)
    annotator.add_replies(node)
    assert len(sans(node)) == 2
    assert "Played by 45%" in node.variations[0].comment


def test_the_comments_give_them_as_they_are():
    ratings = {True: 1585, False: 1500}
    given = Annotator(Searcher(Engine(), 1), Maia(top(2)), ratings, lambda r: r - 372, {True: 1212})
    assert given.said == {True: 1212, False: 1128}


def test_a_move_deep_in_the_tree():
    game = read("1. e4 e5 (1... c5) *")
    path = explore.grow(game, ["e2e4", "c7c5"], "move", "g1f3", tree())
    assert path == ["e2e4", "c7c5", "g1f3"]
    assert "2. Nf3" in str(game)


def test_a_position_is_filled_in_where_it_is():
    game = read("1. e4 *")
    assert explore.grow(game, ["e2e4"], "auto", "", tree()) == ["e2e4"]
    assert len(game.variations[0].variations) >= 2


def test_the_end_of_the_game_is_noted_once_moves_follow_it():
    game = read("1. e4 e5 *")
    explore.grow(game, ["e2e4"], "move", "c7c5", tree())
    assert "[%end]" in game.end().comment
    explore.grow(game, ["e2e4", "e7e5"], "move", "g1f3", tree())
    explore.grow(game, ["e2e4", "e7e5", "g1f3"], "move", "b8c6", tree())
    again = read(str(game))
    assert str(again).count("[%end]") == 1
    assert [n.san() for n in again.mainline()] == ["e4", "e5", "Nf3", "Nc6"]
    assert [n.san() for n in pgnfiles.played(again)] == ["e4", "e5"]
    assert [explore.in_game(n) for n in (again, *again.mainline())] == [True, True, False, False, False]
    assert not explore.in_game(again.variations[0].variations[1])


def test_the_end_is_still_known_without_the_summary():
    text = "1. e4 e5 { After the game: Win by resignation, 2 moves (1-0). } 2. Nf3 *"
    game = read(text)
    explore.set_comment(game, ["e2e4", "e7e5"], "mine")
    assert "After" not in str(game)
    assert len(pgnfiles.played(game)) == 2


def test_castling_as_the_card_writes_it():
    game = read("1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 *")
    path = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5"]
    assert explore.grow(game, path, "move", "e1h1", tree())[-1] == "e1h1"
    assert "O-O" in str(game)
    explore.grow(game, [*path, "e1h1"], "auto", "", tree())


def test_an_illegal_move():
    game = read("1. e4 *")
    with pytest.raises(ValueError, match="illegal"):
        explore.grow(game, [], "move", "e2e5", tree())


# What a comment keeps for the card.


def test_every_annotated_move_carries_its_numbers():
    game = annotate("1. f3 *", BLUNDER)
    e4 = moveinfo.read(game.variations[1].comment)
    assert e4["sf"] == 1
    assert e4["loss"] == 0
    assert e4["p"] == 0.45
    assert moveinfo.read(game.variations[0].comment)["loss"] > 20


def test_words_change_and_commands_stay():
    out = moveinfo.with_text("Old. [%eval 0.3] [%kr sf=1]", "mine {x}")
    assert out == "mine (x) [%eval 0.3] [%kr sf=1]"


# The live search.

EVALS = {uci("e2e4"): Eval(cp=40), uci("d2d4"): Eval(cp=35), uci("f2f3"): Eval(cp=-300)}
JUDGED = explore.judge(chess.Board(), EVALS, [(uci("e2e4"), 0.6), (uci("f2f3"), 0.1)])


def test_judge():
    assert [j["nag"] for j in JUDGED] == [nags.GOOD, nags.GOOD, nags.BLUNDER]
    assert JUDGED[0]["info"] == {"sf": 1, "loss": 0, "maia": 1, "p": 0.6}


def test_refresh_marks_a_variation():
    game = read("1. e4 (1. f3 $1) *")
    explore.refresh(game, EVALS, JUDGED, True, 20, 12)
    assert game.variations[1].nags == {nags.BLUNDER}
    assert "[%eval -3.00,20]" in game.variations[1].comment


@pytest.mark.parametrize(
    ("stored", "floor", "replaced"), [("0.50,19", 12, True), ("0.50,20", 12, False), ("0.50", 25, False)]
)
def test_refresh_replaces_only_a_shallower_evaluation(stored, floor, replaced):
    game = read("1. e4 (1. f3 { [%eval " + stored + "] }) *")
    explore.refresh(game, EVALS, JUDGED, True, 20, floor)
    assert ("-3.00,20" in game.variations[1].comment) == replaced


def settled(game, evals=None, depth=20, floor=12, node=None, held=None):
    """What a search to `depth` finds to hold, as `Held.settled` gives it."""
    held = held or explore.Held(game, floor)
    evals = evals or EVALS
    judged = explore.judge(chess.Board(), evals, [])
    explore.refresh(node or game, evals, judged, True, depth, floor, held=held)
    return held.settled()


def test_refresh_neither_makes_nor_unmakes_a_mistake_of_the_game():
    game = read("1. f3 $1 *")
    assert settled(game) == {}
    assert game.variations[0].nags == {nags.GOOD}
    game = read("1. e4 $4 *")
    assert settled(game) == {1: (20, nags.GOOD)}
    assert game.variations[0].nags == {nags.BLUNDER}


@pytest.mark.parametrize(
    ("depth", "floor", "holds"), [(13, 12, False), (15, 12, False), (16, 12, True), (21, 20, False), (24, 20, True)]
)
def test_a_mistake_holds_by_a_clearly_deeper_search_only(depth, floor, holds):
    assert bool(settled(read("1. e4 $4 *"), depth=depth, floor=floor)) == holds


def test_a_forced_mate_is_searched_no_deeper():
    evals = {uci("e2e4"): Eval(mate=3), uci("d2d4"): Eval(cp=0)}
    game = read("1. e4 $6 *")
    assert settled(game, evals, depth=16, floor=14)


@pytest.mark.parametrize(
    "later",
    [
        {uci("d2d4"): Eval(cp=300), uci("e2e4"): Eval(cp=0)},
        {uci("d2d4"): Eval(cp=300), uci("c2c4"): Eval(cp=290)},  # e4 is not in the list any more
    ],
)
def test_a_deeper_search_takes_back_that_a_mistake_holds(later):
    game = read("1. e4 $4 *")
    held = explore.Held(game, 12)
    assert settled(game, held=held)
    assert settled(game, later, depth=21, held=held) == {}


def test_clearing_a_mistake():
    said = (
        "Loses 30% (50% → 20%). Best was d4 (50%). This blunder is expected from a player rated 1500 (Maia-3: 12% "
        "for it, <1% for d4). Finding a good move here is only expected from about 1900. I saw a ghost."
    )
    saved = read("1. e4 $4 $14 { " + said + " [%best 1 0 d2d4] } *").variations[0]
    game = read("1. e4 $4 { Not saved. } *")
    settled(game)
    explore.clear(saved, game.variations[0], 20, nags.GOOD)
    assert saved.nags == {nags.GOOD, 14}
    words = moveinfo.words(saved.comment)
    assert words == "A deeper search (depth 20) finds that this move holds. I saw a ghost."
    assert saved.eval_depth() == 20
    assert "loss" in moveinfo.read(saved.comment)
    best = moveinfo.read_best(saved.comment)
    assert ([m.uci() for m in best.good], best.only) == (["d2d4", "e2e4"], False)
    assert moveinfo.is_held(saved.comment)


@pytest.mark.parametrize(
    ("before", "nag", "p", "after"),
    [
        ("[%best 1 1 d2d4]", nags.GOOD, 0.05, "[%best 0 2 d2d4,e2e4]"),
        ("[%best 1 1 d2d4]", nags.ONLY, 0.5, "[%best 1 0 e2e4]"),
        ("[%best 1 1 d2d4]", nags.BRILLIANT, 0.05, "[%best 1 1 e2e4]"),
        ("[%best 1 1 d2d4]", 0, 0.5, "[%best 0 0 -]"),
        ("Mine.", nags.GOOD, 0.5, "Mine."),
    ],
)
def test_the_good_moves_once_a_mistake_holds(before, nag, p, after):
    assert moveinfo.now_holds(before, uci("e2e4"), nag, p) == after


def test_a_mark_of_the_players_neither_hides_a_mistake_nor_goes():
    game = read("1. e4 $4 $18 (1. d4 $14) *")
    assert settled(game)
    assert game.variations[0].nags == {nags.BLUNDER, 18}
    assert 14 in game.variations[1].nags


def test_what_is_said_of_a_mistake_is_told_from_the_players_words():
    board = chess.Board()
    pos = Mock(best=Eval(cp=40), best_move=uci("e2e4"))
    for after, nag, now in ((Eval(cp=-300), nags.BLUNDER, 25), (Eval(mate=-2), nags.BLUNDER, 0)):
        text = comments.of_move(board, pos, after, nag, probability=0, trap=0, rating=1500, opponent_rating=1500)
        assert text == f"Loses {54 - now}% (54% → {now}%). Best was e4."
        for said in (text, text.replace("e4.", "e4 (54%).")):  # as 0.4 wrote it
            assert comments.without_error(f"{said} Mine.") == "Mine.", said
    pos = Mock(best=Eval(mate=3), best_move=uci("e2e4"))
    for after in (Eval(cp=100), Eval(mate=5)):
        text = comments.of_move(board, pos, after, nags.MISTAKE, probability=0, trap=0, rating=1, opponent_rating=1)
        assert comments.without_error(text) == "", text
    for expected, found in ((False, None), (True, None), (True, 1900)):
        text = comments.of_error(nags.DUBIOUS, 1500, 0.005, "Nf3", 0.4, expected, found)
        assert comments.without_error(f"Mine. {text}") == "Mine.", text


def test_a_repetition_clears_nothing():
    game = read("1. Nf3 Nf6 2. Ng1 Ng8 3. e4 $4 *")
    node = game.variations[0].variations[0].variations[0].variations[0]
    assert settled(game, node=node) == {}
    assert node.variations[0].nags == {nags.BLUNDER}


def test_a_cleared_mistake_keeps_the_game_summary():
    game = read("1. e4 $2 { Loses 12% (50% → 38%). Best was d4 (50%). After the game: 3 losses • a draw } *")
    explore.clear(game.variations[0], game.variations[0], 20, nags.GOOD)
    assert moveinfo.words(game.variations[0].comment).endswith("holds. After the game: 3 losses • a draw")


def test_refresh_keeps_a_mistake_of_the_game_that_does_not_hold():
    evals = {uci("e2e4"): Eval(cp=40), uci("d2d4"): Eval(cp=0)}  # d4 loses 3.7: no mistake, and no ! either
    game = read("1. d4 $6 *")
    assert settled(game, evals) == {}
    assert game.variations[0].nags == {nags.DUBIOUS}


def test_a_variation_or_a_shallower_search_clears_nothing():
    game = read("1. d4 (1. e4 $4) *")
    assert settled(game) == {}
    assert game.variations[1].nags == {nags.GOOD}
    game = read("1. e4 $4 { [%eval -3.00,22] } *")
    assert settled(game) == {}
    assert game.variations[0].nags == {nags.BLUNDER}
    game = read("1. e4 $4 *")  # unscored: as deep as the annotation
    assert settled(game, depth=12) == {}
    assert game.variations[0].nags == {nags.BLUNDER}


# The search of the whole game.


def test_shallowest_first():
    d = explore.Depths()
    d.note("a", 20, False)
    d.note("b", 12, False)
    d.note("c", 30, False)
    d.note("d", 18, True)
    assert d.open(["a", "b", "c", "d", "e"]) == ["e", "b", "a"]


def test_in_steps_up_to_the_cap():
    d = explore.Depths()
    assert d.target("a") == 16
    d.note("a", 20, False)
    assert d.target("a") == 24
    d.note("a", 28, False)
    assert d.target("a") == 30


def test_a_shallower_search_takes_nothing_back():
    d = explore.Depths()
    d.note("a", 30, False)
    d.note("a", 12, False)
    assert d.settled("a")


def test_a_mate_seen_shallowly_is_not_settled():
    d = explore.Depths()
    d.note("a", 12, True)
    assert not d.settled("a")


def test_the_positions_of_a_game():
    game = read("1. e4 { [%eval 0.3,20] } (1. d4 { [%eval 0.2] }) e5 *")
    found = explore.positions(game, floor=12)
    assert [(b.fullmove_number, b.turn, d) for b, d, _ in found[:2]] == [(1, True, 12), (1, False, 0)]
    assert len(found) == 4


def test_maias_moves_with_stockfishs_verdicts():
    board = chess.Board()
    evals = {
        uci("e2e4"): Eval(cp=30),
        uci("d2d4"): Eval(cp=25),
        uci("g1f3"): Eval(cp=20),
        uci("f2f3"): Eval(cp=-300),
    }
    policy = [(uci("f2f3"), 0.5), (uci("d2d4"), 0.35), (uci("e2e4"), 0.1), (uci("g1f3"), 0.05)]
    found = {r["uci"]: r for r in explore.replies(board, evals, policy)}
    assert set(found) == {"f2f3", "d2d4"}
    assert found["f2f3"]["nag"] == nags.BLUNDER
    assert found["f2f3"]["info"]["maia"] == 1
    assert "sf" not in found["f2f3"]["info"]  # not every move was searched


def threats(now, evals, policy=(), free=None, third=None):
    first = [Eval(cp=0)] * 2 + [third or free] + [free] * 2 if free else []
    board = chess.Board()
    moves = [(uci(m), p) for m, p in policy]
    evals = {uci(m): e for m, e in evals.items()}
    return {t["uci"]: (t["expected"], t["info"]["gain"]) for t in explore.threats(board, now, first, evals, moves)}


def test_only_what_wins_something_and_is_good_or_expected():
    evals = {"e2e4": Eval(cp=200), "d2d4": Eval(cp=100), "g1f3": Eval(cp=90), "a2a3": Eval(cp=30)}
    policy = [("d2d4", 0.6), ("a2a3", 0.3)]
    assert threats(Eval(cp=0), evals, policy) == {"e2e4": (False, 17.6), "d2d4": (True, 9.1)}
    assert threats(Eval(cp=180), evals, policy) == {}


def test_what_any_free_move_wins_is_no_threat():
    evals = {"e2e4": Eval(cp=150), "d2d4": Eval(cp=70)}
    policy = [("d2d4", 0.9)]
    assert list(threats(Eval(cp=0), evals, policy)) == ["e2e4", "d2d4"]
    assert list(threats(Eval(cp=0), evals, policy, free=Eval(cp=50))) == ["e2e4"]
    evals = {"e2e4": Eval(cp=410), "d2d4": Eval(cp=400)}  # when all of them win a lot they are threats
    assert list(threats(Eval(cp=0), evals, free=Eval(cp=400))) == ["e2e4", "d2d4"]


def test_what_only_parries_a_tactic_is_no_threat():
    lost, level = Eval(cp=-900), Eval(cp=0)  # the other side is about to win a queen, and any move saves it
    assert threats(lost, {"e2e4": Eval(cp=20), "d2d4": level}, free=Eval(cp=-20)) == {}
    evals = {"e2e4": Eval(cp=500), "d2d4": level}  # and this one wins something as well
    assert list(threats(lost, evals, free=Eval(cp=-20))) == ["e2e4"]
    assert list(threats(lost, evals, free=Eval(cp=-880))) == ["e2e4"]
    evals = {"e2e4": level, "d2d4": Eval(cp=-880)}  # one that wins the queen back when others don't
    assert list(threats(lost, evals, free=Eval(cp=-880))) == ["e2e4"]


def test_a_queen_is_a_threat_in_a_decided_game_too():
    for scale in (1, 2):  # the phone's Stockfish gives about twice the desktop's
        lost, free = Eval(cp=-1450 * scale), Eval(cp=-1400 * scale)
        for after, threat in ((-900, True), (-1200, False)):
            evals = {"e2e4": Eval(cp=after * scale), "d2d4": free}
            assert bool(threats(lost, evals, free=free)) == threat, (scale, after)
    # three moves that do as much: that is what a free move is worth
    evals = {"e2e4": Eval(cp=-900), "d2d4": Eval(cp=-1400)}
    assert threats(Eval(cp=-1450), evals, free=Eval(cp=-1400), third=Eval(cp=-950)) == {}
    assert threats(Eval(cp=300), {"e2e4": Eval(cp=350), "d2d4": Eval(cp=300)}, free=Eval(cp=300)) == {}


def test_a_mate_is_a_threat_in_a_won_position_too():
    evals = {"e2e4": Eval(mate=2, winner=True), "d2d4": Eval(cp=950)}
    assert list(threats(Eval(cp=990), evals)) == ["e2e4"]
    assert threats(Eval(mate=3, winner=True), evals) == {}  # a move ahead, but the same mate
    assert list(threats(Eval(mate=4, winner=True), evals)) == ["e2e4"]


def test_the_position_after_a_pass():
    board = chess.Board()
    for san in ("e4", "a6", "e5", "d5"):
        board.push_san(san)
    other = explore.passed(board)
    assert (other.turn, other.ep_square) == (chess.BLACK, None)
    board.push_san("Bb5+")
    assert explore.passed(board) is None
    assert board.turn == chess.BLACK


def test_evaluations_from_two_searches_are_ordered():
    evals = [
        Eval(mate=-1, winner=False),
        Eval(cp=50),
        Eval(mate=3, winner=True),
        Eval(mate=1, winner=True),
        Eval(cp=1500),
    ]
    best = sorted(evals, key=lambda e: explore.rank(e, chess.WHITE), reverse=True)
    assert [e.mate or e.cp for e in best] == [1, 3, 1500, 50, -1]


# The live search widens until its last line loses 5 or more.


def run_search(scores, depths=range(1, 15)):
    board = chess.Board()
    moves = list(board.legal_moves)[: len(scores)]
    asked = []

    @contextlib.contextmanager
    def search(n):
        asked.append(n)
        yield (
            {
                "depth": d,
                "multipv": i + 1,
                "pv": [moves[i]],
                "score": chess.engine.PovScore(
                    chess.engine.Cp(scores[i]) if isinstance(scores[i], int) else scores[i], chess.WHITE
                ),
            }
            for d in depths
            for i in range(n)
        )

    return asked, list(explore.live_lines(board, search))


def test_stops_at_the_first_line_that_loses_enough():
    asked, out = run_search([50, 45, 40, -200, -300])
    assert asked == [2, 3, 4]
    assert len(out[-1][1]) == 4


def test_two_lines_when_the_second_already_loses():
    asked, _ = run_search([50, -300])
    assert asked == [2]


def test_from_a_mate_until_a_line_is_no_mate():
    mate = chess.engine.Mate
    # +950 is within 5 of a mate's 100 %: it must stop the search all the same
    asked, _ = run_search([mate(2), mate(3), mate(7), 950, 900])
    assert asked == [2, 3, 4]


def test_from_a_mate_until_a_line_is_mated():
    mate = chess.engine.Mate
    asked, _ = run_search([mate(2), mate(5), mate(-3), mate(-2)])
    assert asked == [2, 3]


def test_when_being_mated_every_mated_line_is_taken():
    mate = chess.engine.Mate
    asked, _ = run_search([mate(-6), mate(-4), mate(-2), mate(3)])
    assert asked == [2, 3, 4]


def test_reports_deepen():
    _, out = run_search([50, -300])
    assert [d for d, _ in out] == sorted(d for d, _ in out)


# What is said of a mistake.


def said_of(pick, rating=1500, pgn="1. f3 *", mine=chess.WHITE):
    class Rated(Maia):
        def policy(self, board, self_elo, oppo_elo):
            self.pick = lambda b: pick(self_elo) if b.fen() == chess.STARTING_FEN else {}
            return super().policy(board, self_elo, oppo_elo)

    game = read(pgn)
    ratings = {True: rating, False: 1400}
    Annotator(Searcher(Engine(BLUNDER, -400), 1), Rated(), ratings).annotate(game, mine=mine)
    return moveinfo.words(game.variations[0].comment)


def test_expected_until_a_higher_rating():
    out = said_of(lambda r: {"f3": 0.4, "e4": 0.2} if r < 1900 else {"f3": 0.1, "e4": 0.6})
    assert "blunder is expected from a player rated 1500 (Maia-3: 40% for it, 20% for e4)." in out
    assert "only expected from about 1900." in out


def test_on_the_scale_of_the_game():
    def policy(board, rating, _):
        names = {"f3": 0.4, "e4": 0.2} if rating < 1900 else {"f3": 0.1, "e4": 0.6}
        return Maia(lambda b: names if b.fen() == chess.STARTING_FEN else {}).policy(board, rating, _)

    game = read("1. f3 *")
    searcher = Searcher(Engine(BLUNDER, -400), 1)
    maia = Mock(policy=policy, outcome=None)
    Annotator(searcher, maia, {True: 1500, False: 1400}, lambda r: r - 480).annotate(game, mine=chess.WHITE)
    out = moveinfo.words(game.variations[0].comment)
    assert "expected from a player rated 1020 " in out
    assert "only expected from about 1400." in out
    assert moveinfo.read(game.variations[0].comment)["gap"] == 400


def test_expected_at_every_rating():
    out = said_of(lambda r: {"f3": 0.4, "e4": 0.2})
    assert "only expected from a chess engine." in out


def test_unexpected():
    out = said_of(lambda r: {"f3": 0.05, "d4": 0.6})
    assert "blunder you wouldn't expect from a player rated 1500 (Maia-3: 5% for it, 60% for d4)." in out
    assert "What was your reasoning?" in out


def test_the_opponents_mistakes_are_not_asked_about():
    out = said_of(lambda r: {"f3": 0.05, "d4": 0.6}, mine=chess.BLACK)
    assert "reasoning" not in out


def test_a_move_played_in_review():
    game = read("1. e4 *")
    table = {"e4": 30, "d4": 25, "a3": 0, "f3": -300}
    tree = Annotator(Searcher(Engine(table, -400), 1), Maia(), {True: 1500, False: 1500})
    explore.grow(game, [], "move", "a2a3", tree)
    said = moveinfo.words(game.variations[1].comment)
    assert "Not a bad move, but better moves were available (best: e4)." in said
    explore.grow(game, [], "move", "a2a3", tree)
    assert moveinfo.words(game.variations[1].comment) == said


def test_several_moves_explained_in_place():
    game = read("1. f3 *")
    tree = Annotator(Searcher(Engine(BLUNDER, -400), 1), Maia(), {True: 1500, False: 1500})
    assert explore.grow(game, [], "explain", "f2f3 h2h4", tree) == []
    assert all(moveinfo.read(v.comment).get("why") for v in game.variations)


# Pausing, cancelling and several engines.


def test_no_search_until_resumed():
    resume = threading.Event()
    searcher = Searcher(Engine(), 1, resume=resume)
    thread = threading.Thread(target=searcher.position, args=(chess.Board(),))
    thread.start()
    thread.join(0.5)
    assert thread.is_alive()
    resume.set()
    thread.join(5)
    assert not thread.is_alive()


def test_cancelling_ends_the_wait():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        Searcher(Engine(), 1, cancel, threading.Event()).position(chess.Board())


def test_the_same_tree_with_several_engines():
    def run(n):
        game = read("1. f3 *")
        searchers = [Searcher(Engine(BLUNDER, -400), 1) for _ in range(n)]
        Annotator(searchers, Maia(known), {True: 1500, False: 1400}).annotate(game)
        return str(game)

    assert run(1) == run(4)


def test_stops():
    ev = threading.Event()
    ev.set()
    with pytest.raises(Cancelled):
        Searcher(Engine(), 1, ev).position(chess.Board())
