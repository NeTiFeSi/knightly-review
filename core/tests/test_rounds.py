"""The rounds of cards per game (#138): round n gives each game its n-th card; a blocked row waits for a later round."""

import unittest

from knightly.supervisor import round_numbers, run_rounds


class RoundNumbersTest(unittest.TestCase):
    def test_a_game_with_no_card_starts_every_game_at_one(self):
        self.assertEqual(round_numbers(3, [0, 2, 2]), [1, 2, 3])

    def test_rounds_start_at_the_least_made_plus_one(self):
        self.assertEqual(round_numbers(3, [1, 2, 3]), [2, 3])

    def test_no_rounds_when_every_game_is_at_the_maximum(self):
        self.assertEqual(round_numbers(2, [2, 2]), [])

    def test_no_limit_is_one_round_without_a_cap(self):
        self.assertEqual(round_numbers(-1, [0, 1]), [-1])

    def test_no_games_starts_at_one(self):
        self.assertEqual(round_numbers(2, []), [1, 2])


class RunRoundsTest(unittest.TestCase):
    def play(self, rows, numbers, blocked=()):
        """Each row is (game, phase). A game takes a row in round n while it has fewer than n cards; a blocked phase
        never takes one."""
        taken, made = [], {}

        def attempt(row, n):
            game, phase = row
            if phase in blocked or made.get(game, 0) >= n:
                return False
            made[game] = made.get(game, 0) + 1
            taken.append((n, game))
            return True

        left = run_rounds(rows, numbers, attempt)
        return taken, left

    def test_every_game_gets_its_first_card_before_any_second(self):
        rows = [("A", "x"), ("A", "x"), ("B", "x")]
        taken, left = self.play(rows, [1, 2])
        self.assertEqual(taken, [(1, "A"), (1, "B"), (2, "A")])
        self.assertEqual(left, [])

    def test_a_game_with_no_possible_card_does_not_hold_the_others_back(self):
        rows = [("A", "closed"), ("B", "x"), ("B", "x")]
        taken, left = self.play(rows, [1, 2], blocked={"closed"})
        self.assertEqual(taken, [(1, "B"), (2, "B")])
        self.assertEqual(left, [("A", "closed")])

    def test_no_rounds_leaves_every_row_open(self):
        rows = [("A", "x")]
        taken, left = self.play(rows, [])
        self.assertEqual((taken, left), ([], rows))


if __name__ == "__main__":
    unittest.main()
