import unittest

from helpers import SCHOLAR_MOVES, scholar_game
from knightly import phases, stats


class PositionPhaseTest(unittest.TestCase):
    def test_each_position_has_the_phase_of_its_game_division(self):
        g = scholar_game(moves=SCHOLAR_MOVES)
        division = phases.divide(g.moves)
        by_ply = stats.collect([g])
        for ply, positions in by_ply.items():
            for pos in positions.values():
                self.assertEqual(pos.phase, phases.phase_at(division, ply))

    def test_the_start_is_the_opening(self):
        g = scholar_game(moves=SCHOLAR_MOVES)
        pos = stats.collect([g])[0]
        self.assertEqual(next(iter(pos.values())).phase, phases.OPENING)


if __name__ == "__main__":
    unittest.main()
