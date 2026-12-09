"""The tactic rule (pillars.py), on hand-built positions. No engine."""

import unittest

import chess
from knightly import material
from knightly.pillars import MINOR, is_tactical


class TacticRuleTest(unittest.TestCase):
    def test_a_mate_in_the_line_is_tactical(self):
        self.assertTrue(is_tactical(True, 0, 0))

    def test_a_material_change_of_a_minor_piece_is_tactical(self):
        self.assertTrue(is_tactical(False, 0, MINOR))
        self.assertTrue(is_tactical(False, 0, -MINOR))

    def test_less_than_a_minor_piece_is_not_tactical(self):
        self.assertFalse(is_tactical(False, 0, MINOR - 1))
        self.assertFalse(is_tactical(False, 5, 5))


class TacticSequenceTest(unittest.TestCase):
    """The tactic rule uses the material after the whole exchange (material.evaluate searches every capture and
    promotion, with the stand-pat option), not only the first recapture. Hand-counted values."""

    def _after(self, fen: str, san: str) -> tuple[int, int]:
        b = chess.Board(fen)
        b.push(b.parse_san(san))
        static = -material.material(b, b.turn)  # the mover's static material right after the move
        settled = -material.evaluate(b)  # the mover's material once the captures are over
        return static, settled

    def test_a_free_pawn_is_not_tactical(self):
        static, settled = self._after("4k3/8/8/3p4/8/2N5/8/4K3 w - - 0 1", "Nxd5")
        self.assertEqual(settled - static, 0)
        self.assertFalse(is_tactical(False, static, settled))

    def test_a_knight_for_a_pawn_is_tactical(self):
        # Nxd5 exd5: the knight is lost for a pawn, 3 points against the static material.
        static, settled = self._after("4k3/8/4p3/3p4/8/2N5/8/4K3 w - - 0 1", "Nxd5")
        self.assertEqual(settled - static, -3)
        self.assertTrue(is_tactical(False, static, settled))

    def test_a_recapture_that_is_recaptured_is_not_tactical(self):
        # Nxd5 Nxd5 Qxd5: the first recapture alone would lose 3 points, the whole exchange is even.
        static, settled = self._after("4k3/8/5n2/3p4/8/2N5/8/3QK3 w - - 0 1", "Nxd5")
        self.assertEqual(settled - static, 0)
        self.assertFalse(is_tactical(False, static, settled))
