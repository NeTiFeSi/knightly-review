"""What stands out in the statistics."""

from knightly import standing
from knightly.standing import BETTER, SAME, WORSE


def share(hits, total):
    return [round(100 * hits / total), hits, total]


def test_a_clear_difference():
    assert standing.verdict(share(2500, 10000), share(2900, 10000), -1) == BETTER
    assert standing.verdict(share(2900, 10000), share(2500, 10000), -1) == WORSE
    assert standing.verdict(share(2900, 10000), share(2500, 10000)) == BETTER


def test_too_few_to_tell():
    assert standing.verdict(share(25, 100), share(29, 100)) is None
    assert standing.verdict(share(20, 20), share(0, 20)) is None
    assert standing.verdict(share(25, 100), share(25, 100)) is None  # the same, but known badly
    assert standing.verdict(None, share(1, 100)) is None


def test_a_difference_too_small_to_matter():
    assert standing.verdict(share(25500, 100000), share(25000, 100000)) == SAME  # though sure
    assert standing.verdict(share(0, 5000), share(0, 5000)) == SAME


def test_none_or_all_of_a_few_is_not_known_well():
    assert standing.verdict(share(0, 30), share(0, 30)) is None
    assert standing.verdict(share(30, 30), share(30, 30)) is None


def verdict_lost(games, more, spread=40.0, theirs=60.0):
    return standing.lost([games, games * more, games * (more**2 + spread**2), games * theirs])


def test_by_the_win_chance_lost_game_by_game():
    assert (verdict_lost(2000, 6), verdict_lost(2000, -6)) == (WORSE, BETTER)
    assert verdict_lost(2000, 1) == SAME
    assert verdict_lost(200, 6) is None  # could be chance
    assert verdict_lost(200, 1) is None  # the same, but known badly
    assert verdict_lost(15, 60, spread=1) is None
    assert standing.lost([100, 0, 0, 0]) is None


USUAL = (500, 50, 450)


def test_against_the_usual_score():
    assert standing.opening([5, 0, 35], USUAL) == WORSE
    assert standing.opening([35, 0, 5], USUAL) == BETTER


def test_few_games_or_a_small_difference_say_nothing():
    assert standing.opening([0, 0, 9], USUAL) is None
    assert standing.opening([9, 0, 11], USUAL) is None
    assert standing.opening([460, 40, 500], USUAL) is None
    assert standing.opening([20, 0, 0], [20, 0, 0]) is None


# What the page shows first.


def group(you, them, apart=None, openings=None, results=None):
    sides = {s: {k: {"lost": 10.0, **m} for k, m in found.items()} for s, found in (("you", you), ("them", them))}
    results = results or [50, 0, 50]
    return {
        **sides,
        "games": 100,
        "verdicts": standing.verdicts(sides["you"], sides["them"], apart or {}),
        "openings": {"white": openings or {}, "black": {}},
        "results": {"white": results, "black": [0, 0, 0]},
    }


def stands_out(*args, **kw):
    found = standing.stands_out(group(*args, **kw))
    return {k: [x["what"] + " " + x["key"] for x in v] for k, v in found.items()}


def phases(**lost):
    """Phases with as many errors on both sides; `lost`: what you and they lose per game, with some spread."""
    you, them, apart = {}, {}, {}
    for name, (mine, theirs) in lost.items():
        key, more, n = f"phase:{name}", mine - theirs, 400
        you[key] = {"errors": share(200, 1000), "lost": mine}
        them[key] = {"errors": share(200, 1000), "lost": theirs}
        apart[key] = [n, n * more, n * (more**2 + 100), n * theirs]
    return you, them, apart


def test_the_most_costly_phase_first_whatever_the_errors():
    out = stands_out(*phases(opening=(12.0, 10.0), middlegame=(40.0, 25.0), endgame=(5.0, 15.0)))
    assert out["worse"] == ["phase phase:middlegame", "phase phase:opening"]
    assert out["better"] == ["phase phase:endgame"]


def test_errors_that_cost_no_more_are_not_a_problem():
    you = {"think:0": {"errors": share(500, 2000), "lost": 5.0}}
    them = {"think:0": {"errors": share(300, 2000), "lost": 15.0}}
    assert stands_out(you, them) == {"better": [], "same": [], "worse": []}
    assert stands_out(them, you) == {"better": [], "same": [], "worse": []}


def test_players_of_other_habits():
    many, few = share(400, 2000), share(100, 2000)
    slow = stands_out({"all": {"trouble": many}}, {"all": {"trouble": few}})
    assert slow["worse"] == ["trouble all"]
    hasty = stands_out({"think:0": {"errors": many}}, {"think:0": {"errors": few}})
    assert hasty["worse"] == ["fast think:0"]
    nervous = stands_out({"trouble": {"errors": many}}, {"trouble": {"errors": few}})
    assert nervous["worse"] == ["hurried trouble"]
    steady = stands_out({"all": {"conversion": share(95, 100)}}, {"all": {"conversion": share(60, 100)}})
    assert steady["better"] == ["conversion all"]


def test_openings():
    out = stands_out({}, {}, openings={"Vienna Game": [2, 0, 28], "Other": [0, 0, 40], "Ruy Lopez": [15, 0, 15]})
    assert out == {"better": [], "same": [], "worse": ["opening Vienna Game"]}


def test_nothing_without_enough_games():
    you = {"all": {"only": share(3, 5)}, "phase:opening": {"errors": share(9, 20)}}
    assert stands_out(you, you) == {"better": [], "same": [], "worse": []}
