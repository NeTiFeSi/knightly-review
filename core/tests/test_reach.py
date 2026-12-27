"""The rating from which Maia-3 expects a move, on a scripted policy."""

import chess
import chess.pgn
from helpers import BLUNDER, Engine, Maia, read
from knightly import explore, moveinfo, reach
from knightly.engine.search import Searcher
from knightly.tree import Annotator

E4, D4, F3 = (chess.Move.from_uci(u) for u in ("e2e4", "d2d4", "f2f3"))


def policy(e4):
    """d4 has 30 % at every rating, e4 what `e4(rating)` says, and f3 the rest."""

    def at(rating):
        p = {E4: e4(rating), D4: 0.3}
        p[F3] = 1 - sum(p.values())
        return sorted(p.items(), key=lambda x: -x[1])

    return at


def found_from(e4, rating=1510):
    return reach.found_from(policy(e4), [E4, D4], rating)


def test_the_lowest_rating_that_plays_it_most():
    assert found_from(lambda r: 0.5 if r >= 1900 else 0.05)[E4] == 1900


def test_nothing_when_the_player_would_find_it():
    assert found_from(lambda r: 0.5)[E4] == reach.NOTHING


def test_nobody_when_it_is_rare_at_every_rating():
    found = found_from(lambda r: 0.05)
    assert found == {E4: reach.NOBODY, D4: reach.NOTHING}


def test_nothing_when_some_would_find_it():
    assert found_from(lambda r: 0.05 if r < 2500 else 0.2)[E4] == reach.NOTHING


def test_a_player_above_the_ratings_asked_for():
    assert found_from(lambda r: 0.05, rating=2900)[E4] == reach.NOBODY


def test_on_the_scale_of_the_game():
    def found(rating, scale):
        return reach.found_from(policy(lambda r: 0.5 if r >= 1900 else 0.05), [E4], rating, scale)[E4]

    assert found(1510, lambda r: r - 480) == 1400
    # However the scales differ, the number is above the player's own.
    assert found(1890, lambda r: 1000 + r / 10) == 1200


class Rated(Maia):
    def policy(self, board, self_elo, oppo_elo):
        start = board.fen() == chess.STARTING_FEN
        self.pick = lambda b: ({"d4": 0.5} if self_elo >= 1900 else {"f3": 0.5}) if start else {}
        return super().policy(board, self_elo, oppo_elo)


# In the file.


def annotated(mine):
    game = read("1. f3 *")
    ratings = {True: 1500, False: 1400}
    Annotator(Searcher(Engine(BLUNDER, -400), 1), Rated(), ratings).annotate(game, mine=mine)
    return game


def test_with_the_good_moves_beside_your_mistake():
    game = annotated(chess.WHITE)
    found = {v.move: moveinfo.read(v.comment).get("from") for v in game.variations}
    assert found == {F3: None, E4: reach.NOBODY, D4: 1900}
    assert "loss" in moveinfo.read(game.variation(D4).comment)


def test_not_beside_the_opponents():
    assert "from=" not in str(annotated(chess.BLACK))


def test_a_deeper_search_keeps_it():
    node = annotated(chess.WHITE)
    evals = {D4: explore.Eval(cp=30), E4: explore.Eval(cp=25)}
    judged = [{"uci": m.uci(), "nag": 1, "info": {"sf": i}} for i, m in enumerate(evals, 1)]
    explore.refresh(node, evals, judged, True, 20, 12)
    assert moveinfo.read(node.variation(D4).comment)["from"] == 1900


def test_asked_for_a_game_without_it():
    game = read('[WhiteElo "1500"]\n[BlackElo "1400"]\n\n1. f3 *')
    assert explore.found_from(game, "lichess", [], "d2d4", Rated()) == 1900


def test_a_chesscom_game_is_answered_on_its_scale():
    def found(control):
        game = read(f'[WhiteElo "1000"]\n[TimeControl "{control}"]\n\n1. f3 *')
        return explore.found_from(game, "chesscom", [], "d2d4", Rated())

    # The first ratings asked for from 1900 on: Lichess blitz 1925 is 1766 there, and rapid 1929 is 1683
    assert found("180+0") == 1800
    assert found("600+0") == 1700


def test_the_time_class_of_a_file():
    def of(source, control):
        return explore.time_class(chess.pgn.Headers({"TimeControl": control} if control else {}), source)

    assert [of("chesscom", c) for c in ("60+0", "300+5", "600+0")] == ["bullet", "blitz", "rapid"]
    assert of("lichess", "300+5") == "rapid"
    assert (of("chesscom", ""), of("pgn", "")) == ("correspondence", "")
