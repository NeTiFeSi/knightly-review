"""The rounds of cards per game (#138): one card each first, a second only once every game has one."""

import unittest

from knightly.supervisor import round_cap


class RoundsTest(unittest.TestCase):
    def test_a_game_without_a_card_keeps_every_game_at_one(self):
        self.assertEqual(round_cap(3, [0, 2, 2]), 1)

    def test_when_every_game_has_one_the_next_round_starts(self):
        self.assertEqual(round_cap(3, [1, 2, 3]), 2)

    def test_never_above_the_configured_maximum(self):
        self.assertEqual(round_cap(2, [5, 5]), 2)

    def test_no_limit_and_no_games_are_as_configured(self):
        self.assertEqual(round_cap(-1, [0, 1]), -1)
        self.assertEqual(round_cap(3, []), 3)


if __name__ == "__main__":
    unittest.main()
