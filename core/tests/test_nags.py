import math

import chess
import pytest
from knightly import nags as n
from knightly.winpct import Eval, K

W, B = chess.WHITE, chess.BLACK


def at(win: float) -> Eval:
    """The evaluation at which White's expected score is `win` (to the centipawn's precision)."""
    return Eval(cp=round(-math.log(100 / win - 1) / K))


def mate(n_: int) -> Eval:
    return Eval(mate=n_, winner=n_ > 0)


# ?!, ? and ??


@pytest.mark.parametrize(
    ("win", "nag"),
    [(66, 0), (64, n.DUBIOUS), (61, n.DUBIOUS), (59, n.MISTAKE), (51, n.MISTAKE), (49, n.BLUNDER)],
)
def test_bands(win, nag):
    assert n.bad(at(70), at(win), W) == nag


def test_loss_is_the_movers():
    assert n.bad(at(30), at(60), B) == n.BLUNDER
    assert n.bad(at(60), at(30), B) == 0


def test_longer_mate():
    assert n.bad(mate(3), mate(5), W) == n.DUBIOUS
    assert n.bad(mate(3), mate(3), W) == 0
    assert n.bad(mate(-2), mate(-6), B) == n.DUBIOUS


def test_lost_mate():
    assert n.bad(mate(3), Eval(cp=900), W) == n.MISTAKE


def test_win_rule_beats_the_mate_rule():
    assert n.bad(mate(3), Eval(cp=100), W) == n.BLUNDER


def test_walking_into_a_mate():
    assert n.bad(at(50), mate(-4), W) == n.BLUNDER


def test_being_mated_sooner_is_no_mistake():
    assert n.bad(mate(-8), mate(-2), W) == 0


def test_holds():
    assert n.holds(at(70), at(68.2), W)
    assert not n.holds(at(70), at(67.5), W)
    assert not n.holds(mate(3), mate(5), W)


# The only move.


def test_every_other_move_loses_ten():
    assert n.is_only(at(70), [at(59), at(20)], W)
    assert not n.is_only(at(70), [at(59), at(63)], W)


def test_a_single_legal_move_is_not_one():
    assert not n.is_only(at(70), [], W)


# The marks of good moves.


def refined(win=70, good=True, only=False, p=0.5, trap=0.0):
    return n.refined(at(70), at(win), W, good=good, only=only, probability=p, trap=trap)


def test_good():
    assert refined() == n.GOOD


def test_every_move_holds():
    assert refined(good=False) == 0


def test_only():
    assert refined(only=True) == n.ONLY


def test_brilliant():
    assert refined(only=True, p=0.099) == n.BRILLIANT
    assert refined(only=True, p=0.1) == n.ONLY
    assert refined(p=0.04) == n.GOOD


def test_rare_but_not_good():
    assert refined(win=66, good=False, p=0.01) == 0


def test_interesting():
    assert refined(win=66, good=False, trap=0.6) == n.INTERESTING
    assert refined(win=66, good=False, trap=0.5) == 0
    assert refined(trap=0.6) == n.INTERESTING


def test_priority():
    assert refined(only=True, trap=0.9) == n.ONLY
    assert refined(only=True, p=0.01, trap=0.9) == n.BRILLIANT


def test_a_bad_move_stays_bad():
    assert refined(win=55, good=False, p=0.01, trap=0.9) == n.MISTAKE
