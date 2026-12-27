import chess
import chess.engine
import pytest
from knightly.winpct import Eval, of_game_over


@pytest.mark.parametrize(("cp", "win"), [(0, 50), (100, 59.10), (-300, 24.89)])
def test_lichess_formula(cp, win):
    assert Eval(cp=cp).win(chess.WHITE) == pytest.approx(win, abs=0.01)


@pytest.mark.parametrize("cp", [-700, -35, 0, 120, 999])
def test_the_two_sides_add_up(cp):
    assert Eval(cp=cp).win(chess.WHITE) + Eval(cp=cp).win(chess.BLACK) == pytest.approx(100, abs=1e-7)


def test_clamped():
    assert Eval(cp=5000).win(chess.WHITE) == Eval(cp=1000).win(chess.WHITE)


def test_mates():
    e = Eval.of(chess.engine.PovScore(chess.engine.Mate(3), chess.BLACK))
    assert e.mate_for(chess.BLACK) == 3
    assert e.mate_for(chess.WHITE) is None
    assert (e.win(chess.BLACK), e.win(chess.WHITE)) == (100, 0)


def test_mate_on_the_board():
    b = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
    e = of_game_over(b)
    assert e.mate_for(chess.BLACK) == 0
    assert e.pov() is None


def test_stalemate():
    assert of_game_over(chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")).win(chess.WHITE) == 50
