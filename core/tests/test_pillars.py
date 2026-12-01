"""The counts of a position (pillars.py) and the tactic rule, on hand-built positions. No engine."""

import unittest

import chess
from knightly import material
from knightly.pillars import MINOR, checks, counts, is_tactical


def board(*sans: str, fen: str = chess.STARTING_FEN) -> chess.Board:
    b = chess.Board(fen)
    for s in sans:
        b.push_san(s)
    return b


class CountsTest(unittest.TestCase):
    def test_the_start_position(self):
        for color in (chess.WHITE, chess.BLACK):
            c = counts(chess.Board(), color)
            self.assertEqual(c.pieces, {chess.QUEEN: 1, chess.ROOK: 2, chess.BISHOP: 2, chess.KNIGHT: 2, chess.PAWN: 8})
            self.assertEqual((c.mobility, c.space, c.weak_pawns), (20, 0, 0))

    def test_mobility_is_counted_for_the_side_not_to_move_too(self):
        # After 1.e4 it is Black's turn; White would have 30 legal moves.
        self.assertEqual(counts(board("e4"), chess.WHITE).mobility, 30)
        self.assertEqual(counts(board("e4"), chess.BLACK).mobility, 20)

    def test_space_is_the_squares_attacked_in_the_opponents_half(self):
        # 1.e4: the pawn hits d5 and f5, the bishop b5 and a6, the queen h5.
        self.assertEqual(counts(board("e4"), chess.WHITE).space, 5)

    def test_the_king_does_not_count_for_space(self):
        b = chess.Board("8/8/8/4K3/8/8/8/k7 w - - 0 1")  # the white king attacks d6, e6, f6
        self.assertEqual(counts(b, chess.WHITE).space, 0)

    def test_weak_pawns_are_doubled_or_isolated_counted_once(self):
        doubled = chess.Board("4k3/8/8/8/8/1P6/1PP5/4K3 w - - 0 1")  # b2 b3 doubled, c2 next to them
        self.assertEqual(counts(doubled, chess.WHITE).weak_pawns, 2)
        isolated = chess.Board("4k3/8/8/8/8/8/P6P/4K3 w - - 0 1")  # a2 and h2
        self.assertEqual(counts(isolated, chess.WHITE).weak_pawns, 2)
        both = chess.Board("4k3/8/8/8/8/P7/P7/4K3 w - - 0 1")  # a2 a3: doubled and isolated, each once
        self.assertEqual(counts(both, chess.WHITE).weak_pawns, 2)
        healthy = chess.Board("4k3/8/8/8/8/8/PPP5/4K3 w - - 0 1")
        self.assertEqual(counts(healthy, chess.WHITE).weak_pawns, 0)


class ChecksTest(unittest.TestCase):
    def test_checks_given_and_received_along_a_line(self):
        b, line = chess.Board(), []
        for s in ["e4", "e5", "Qh5", "Nc6", "Bc4", "Nf6", "Qxf7#"]:
            line.append(b.parse_san(s))
            b.push(line[-1])
        self.assertEqual(checks(chess.Board(), line, chess.WHITE), (1, 0))
        self.assertEqual(checks(chess.Board(), line, chess.BLACK), (0, 1))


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
