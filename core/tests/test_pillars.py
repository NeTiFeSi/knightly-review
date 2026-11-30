"""The five criteria of a position (pillars.py) and the tactic rule, on hand-built positions. No engine."""

import unittest

import chess
from knightly import material
from knightly.pillars import CRITERIA, MINOR, is_tactical, profile
from knightly.pillars import _king_safety_one, _pawns_one, _space_one


class ProfileTest(unittest.TestCase):
    def test_start_position_is_level(self):
        p = profile(chess.Board())
        self.assertEqual(set(p), set(CRITERIA))
        for key in CRITERIA:
            self.assertEqual(p[key], 0.0, key)

    def test_mirror_gives_the_same_profile(self):
        # The same position seen from the other side (colours swapped, the side to move too) is the same profile.
        b = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
        self.assertEqual(profile(b), profile(b.mirror()))

    def test_material_is_the_settled_material_of_the_side_to_move(self):
        b = chess.Board("6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1")
        self.assertEqual(profile(b)["material"], material.evaluate(b))
        self.assertEqual(profile(b)["material"], 5.0)

    def test_king_safety_counts_even_without_queens_or_rooks(self):
        b = chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        self.assertIsNotNone(profile(b)["king_safety"])

    def test_a_missing_king_gives_no_king_safety(self):
        b = chess.Board("8/8/8/8/8/8/4P3/4K3 w - - 0 1")
        b.remove_piece_at(chess.E1)
        self.assertIsNone(_king_safety_one(b, chess.WHITE))


class KingSafetyTest(unittest.TestCase):
    def test_a_missing_pawn_shield_lowers_the_score(self):
        shielded = chess.Board("6k1/8/8/8/8/8/5PPP/3R2K1 w - - 0 1")  # f2 g2 h2 in front of the king
        bare = chess.Board("6k1/8/8/8/8/8/8/3R2K1 w - - 0 1")  # no shield
        self.assertGreater(_king_safety_one(shielded, chess.WHITE), _king_safety_one(bare, chess.WHITE))

    def test_enemy_attacks_on_the_king_zone_lower_the_score(self):
        calm = chess.Board("6k1/8/8/8/8/8/5PPP/3R2K1 w - - 0 1")
        attacked = chess.Board("6k1/8/8/8/8/8/5PPP/3R2K1 w - - 0 1")
        attacked.set_piece_at(chess.H3, chess.Piece(chess.QUEEN, chess.BLACK))  # the queen eyes h2, g2 and the zone
        self.assertLess(_king_safety_one(attacked, chess.WHITE), _king_safety_one(calm, chess.WHITE))


class PawnsTest(unittest.TestCase):
    def test_doubled_and_isolated_pawns_are_penalised(self):
        healthy = chess.Board("4k3/8/8/8/8/2P5/1P6/4K3 w - - 0 1")  # b2, c3: a connected pair, nothing doubled
        doubled = chess.Board("4k3/8/8/8/8/1P6/1P6/4K3 w - - 0 1")  # b2 and b3: doubled on the b-file
        isolated = chess.Board("4k3/8/8/8/8/8/1P1P4/4K3 w - - 0 1")  # b2 and d2: both isolated, not doubled
        self.assertGreater(_pawns_one(healthy, chess.WHITE), _pawns_one(doubled, chess.WHITE))
        self.assertGreater(_pawns_one(healthy, chess.WHITE), _pawns_one(isolated, chess.WHITE))

    def test_a_passed_pawn_gains_more_the_further_it_has_advanced(self):
        low = chess.Board("4k3/p7/8/8/8/8/4P3/4K3 w - - 0 1")  # e2 passed; black a7 is far away
        high = chess.Board("4k3/p7/8/4P3/8/8/8/4K3 w - - 0 1")  # e5 passed
        self.assertGreater(_pawns_one(high, chess.WHITE), _pawns_one(low, chess.WHITE))

    def test_a_blocked_pawn_is_not_passed(self):
        blocked = chess.Board("4k3/4p3/8/4P3/8/8/8/4K3 w - - 0 1")  # e7 blocks e5 on the same file
        free = chess.Board("4k3/8/8/4P3/8/8/8/4K3 w - - 0 1")
        self.assertGreater(_pawns_one(free, chess.WHITE), _pawns_one(blocked, chess.WHITE))


class SpaceTest(unittest.TestCase):
    def test_squares_in_the_opponents_half_count(self):
        advanced = chess.Board("4k3/8/8/3PP3/8/8/8/4K3 w - - 0 1")  # pawns on the fifth rank
        behind = chess.Board("4k3/8/8/8/8/8/3PP3/4K3 w - - 0 1")  # the same pawns on the second rank
        self.assertGreater(_space_one(advanced, chess.WHITE), _space_one(behind, chess.WHITE))


class TacticRuleTest(unittest.TestCase):
    def test_a_mate_in_the_line_is_tactical(self):
        self.assertTrue(is_tactical(True, 0, 0))

    def test_a_material_change_of_a_minor_piece_is_tactical(self):
        self.assertTrue(is_tactical(False, 0, MINOR))
        self.assertTrue(is_tactical(False, 0, -MINOR))

    def test_less_than_a_minor_piece_is_not_tactical(self):
        self.assertFalse(is_tactical(False, 0, MINOR - 1))
        self.assertFalse(is_tactical(False, 5, 5))


if __name__ == "__main__":
    unittest.main()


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
