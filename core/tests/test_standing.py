"""What stands out in the statistics."""

import unittest

from knightly import standing
from knightly.standing import BETTER, SAME, WORSE


def share(hits, total):
    return [round(100 * hits / total), hits, total]


class Verdict(unittest.TestCase):
    def test_a_clear_difference(self):
        self.assertEqual(standing.verdict(share(2500, 10000), share(2900, 10000), -1), BETTER)
        self.assertEqual(standing.verdict(share(2900, 10000), share(2500, 10000), -1), WORSE)
        self.assertEqual(standing.verdict(share(2900, 10000), share(2500, 10000)), BETTER)

    def test_too_few_to_tell(self):
        self.assertIsNone(standing.verdict(share(25, 100), share(29, 100)))
        self.assertIsNone(standing.verdict(share(20, 20), share(0, 20)))
        self.assertIsNone(standing.verdict(share(25, 100), share(25, 100)))  # the same, but known badly
        self.assertIsNone(standing.verdict(None, share(1, 100)))

    def test_a_difference_too_small_to_matter(self):
        self.assertEqual(standing.verdict(share(25500, 100000), share(25000, 100000)), SAME)  # though sure
        self.assertEqual(standing.verdict(share(0, 5000), share(0, 5000)), SAME)

    def test_none_or_all_of_a_few_is_not_known_well(self):
        self.assertIsNone(standing.verdict(share(0, 30), share(0, 30)))
        self.assertIsNone(standing.verdict(share(30, 30), share(30, 30)))


class Lost(unittest.TestCase):
    def verdict(self, games, more, spread=40.0, theirs=60.0):
        return standing.lost([games, games * more, games * (more**2 + spread**2), games * theirs])

    def test_by_the_win_chance_lost_game_by_game(self):
        self.assertEqual((self.verdict(2000, 6), self.verdict(2000, -6)), (WORSE, BETTER))
        self.assertEqual(self.verdict(2000, 1), SAME)
        self.assertIsNone(self.verdict(200, 6))  # could be chance
        self.assertIsNone(self.verdict(200, 1))  # the same, but known badly
        self.assertIsNone(self.verdict(15, 60, spread=1))
        self.assertIsNone(standing.lost([100, 0, 0, 0]))


class Opening(unittest.TestCase):
    USUAL = (500, 50, 450)

    def test_against_the_usual_score(self):
        self.assertEqual(standing.opening([5, 0, 35], self.USUAL), WORSE)
        self.assertEqual(standing.opening([35, 0, 5], self.USUAL), BETTER)

    def test_few_games_or_a_small_difference_say_nothing(self):
        self.assertIsNone(standing.opening([0, 0, 9], self.USUAL))
        self.assertIsNone(standing.opening([9, 0, 11], self.USUAL))
        self.assertIsNone(standing.opening([460, 40, 500], self.USUAL))
        self.assertIsNone(standing.opening([20, 0, 0], [20, 0, 0]))


class StandsOut(unittest.TestCase):
    def group(self, you, them, apart=None, openings=None, results=None):
        sides = {s: {k: {"lost": 10.0, **m} for k, m in found.items()} for s, found in (("you", you), ("them", them))}
        results = results or [50, 0, 50]
        return {
            **sides,
            "games": 100,
            "verdicts": standing.verdicts(sides["you"], sides["them"], apart or {}),
            "openings": {"white": openings or {}, "black": {}},
            "results": {"white": results, "black": [0, 0, 0]},
        }

    def out(self, *args, **kw):
        found = standing.stands_out(self.group(*args, **kw))
        return {k: [x["what"] + " " + x["key"] for x in v] for k, v in found.items()}

    def phases(self, **lost):
        """Phases with as many errors on both sides; `lost`: what you and they lose per game, with some spread."""
        you, them, apart = {}, {}, {}
        for name, (mine, theirs) in lost.items():
            key, more, n = f"phase:{name}", mine - theirs, 400
            you[key] = {"errors": share(200, 1000), "lost": mine}
            them[key] = {"errors": share(200, 1000), "lost": theirs}
            apart[key] = [n, n * more, n * (more**2 + 100), n * theirs]
        return you, them, apart

    def test_the_most_costly_phase_first_whatever_the_errors(self):
        out = self.out(*self.phases(opening=(12.0, 10.0), middlegame=(40.0, 25.0), endgame=(5.0, 15.0)))
        self.assertEqual(out["worse"], ["phase phase:middlegame", "phase phase:opening"])
        self.assertEqual(out["better"], ["phase phase:endgame"])

    def test_errors_that_cost_no_more_are_not_a_problem(self):
        you = {"think:0": {"errors": share(500, 2000), "lost": 5.0}}
        them = {"think:0": {"errors": share(300, 2000), "lost": 15.0}}
        self.assertEqual(self.out(you, them), {"better": [], "same": [], "worse": []})
        self.assertEqual(self.out(them, you), {"better": [], "same": [], "worse": []})

    def test_players_of_other_habits(self):
        many, few = share(400, 2000), share(100, 2000)
        slow = self.out({"all": {"trouble": many}}, {"all": {"trouble": few}})
        self.assertEqual(slow["worse"], ["trouble all"])
        hasty = self.out({"think:0": {"errors": many}}, {"think:0": {"errors": few}})
        self.assertEqual(hasty["worse"], ["fast think:0"])
        nervous = self.out({"trouble": {"errors": many}}, {"trouble": {"errors": few}})
        self.assertEqual(nervous["worse"], ["hurried trouble"])
        steady = self.out({"all": {"conversion": share(95, 100)}}, {"all": {"conversion": share(60, 100)}})
        self.assertEqual(steady["better"], ["conversion all"])

    def test_openings(self):
        out = self.out({}, {}, openings={"Vienna Game": [2, 0, 28], "Other": [0, 0, 40], "Ruy Lopez": [15, 0, 15]})
        self.assertEqual(out, {"better": [], "same": [], "worse": ["opening Vienna Game"]})

    def test_nothing_without_enough_games(self):
        you = {"all": {"only": share(3, 5)}, "phase:opening": {"errors": share(9, 20)}}
        self.assertEqual(self.out(you, you), {"better": [], "same": [], "worse": []})


if __name__ == "__main__":
    unittest.main()
