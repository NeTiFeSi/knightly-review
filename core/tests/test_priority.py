"""Which mistakes come first."""

import pytest
from knightly import comments, nags, pgnfiles, priority
from knightly.priority import LAST, Card, Mistake


def said(expected, found_at=None):
    return comments.of_error(nags.MISTAKE, 1500, 0.4, "e4", 0.2, expected, found_at)


def test_what_the_comment_says():
    assert comments.expectation("Loses 12%. " + said(False)) == (False, 0, None)
    assert comments.expectation(said(True, 1900)) == (True, 1500, 1900)
    assert comments.expectation(said(True)) == (True, 1500, None)
    assert comments.expectation(said(True, 1900).replace(" is only", "\nis only")) == (True, 1500, 1900)
    assert comments.expectation("My own words") is None


# What a mistake is worth learning.


def worth(comment="", loss=20, date="2026.12.01"):
    pgn = f'[Date "{date}"]\n\n1. e4 e5 2. Ke2 $4 {{ {comment} [%kr loss={loss}] }} (2. Nf3 {{ no }}) Nc6 *'
    (one,) = priority.of_game(pgnfiles.read_mainline(pgn), [3])
    assert one.ply == 3
    assert one.what.endswith(" e1e2")
    return one.worth


def test_a_bigger_loss_is_worth_more_up_to_a_point():
    assert worth(loss=20) > worth(loss=10)
    assert worth(loss=40) == worth(loss=90)
    assert worth(loss=0) == worth(loss=1)  # a longer mate loses nothing


def test_older_files_without_the_number():
    def marked(comment, mark):
        pgn = f"1. f3 {mark} {{ {comment} }} *"
        return priority.of_game(pgnfiles.read_mainline(pgn), [1])[0].worth

    assert marked("Loses 12% (54% → 42%).", "$2") == marked("[%kr loss=12]", "$2")
    marks = [marked("", mark) for mark in ("$6", "$2", "$4")]
    assert marks == sorted(marks)
    assert marks[0] > marked("[%kr loss=1]", "$6")


def test_what_is_within_reach_is_worth_more():
    order = [worth(said(*x)) for x in ((False,), (True, 1800), (True, 2300), (True, None))]
    assert order == sorted(order, reverse=True)
    assert len(set(order)) == 4


def test_the_reach_is_measured_on_lichess():
    # 600 points on the game's scale can be 375 on Lichess's.
    near, far = worth(said(True, 1800)), worth(said(True, 2300))
    assert worth(said(True, 2100) + " [%kr gap=375 loss=20]") == near
    assert worth(said(True, 1800) + " [%kr gap=500 loss=20]") == far


def test_a_recent_game_is_worth_more():
    half = worth(loss=20, date="2026.10.02") - worth(loss=10, date="2026.12.01")
    assert half == pytest.approx(0, abs=1e-7)  # 60 days are worth twice the loss
    assert worth(date="????.??.??") < worth(date="2011.01.01")
    assert worth(date="2026.13.40") == worth(date="????.??.??")


# The order of the new cards.


def at(*cards):
    """`cards`: what it is, its worth, and maybe `learned`, `suspended` or `lost` (not in the game any more)."""
    return priority.positions(
        Card(
            i,
            None if "lost" in state else Mistake(1, what, worth),
            new="learned" not in state,
            suspended="suspended" in state,
        )
        for i, (what, worth, *state) in enumerate(cards)
    )


def test_the_most_worth_first():
    found = at(("a", 65.0), ("b", 66.0))
    assert found[1] < found[0]


def test_of_the_same_mistake_the_most_recent_comes_early_and_the_others_last():
    found = at(("a", 61.0), ("a", 63.0), ("a", 62.0))
    assert (found[0], found[2]) == (LAST, LAST)
    assert found[1] < at(("a", 63.0))[0]  # made three times


def test_what_is_being_learned_comes_last():
    assert at(("a", 60.0, "learned"), ("a", 65.0)) == {1: LAST}


def test_a_suspended_card_leaves_its_place_to_the_next():
    found = at(("a", 61.0), ("a", 63.0, "suspended"))
    assert found[1] == LAST
    assert found[0] < LAST
    assert at(("a", 63.0, "suspended")) == {0: LAST}


def test_a_card_whose_mistake_is_gone_comes_last():
    assert at(("a", 61.0, "lost")) == {0: LAST}


@pytest.mark.parametrize("worth", [0.0, 500.0])
def test_positions_stay_in_what_anki_takes(worth):
    assert 1 <= at(("a", worth))[0] < LAST
