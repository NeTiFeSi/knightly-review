"""The material engine (material.py) and the sacrifices it tells."""

import tempfile
import unittest
from pathlib import Path

import chess
from knightly.cache import SqliteCache, fen_key
from knightly.config import Config
from knightly.engine.analyse import Analyser
from knightly.material import VERSION, evaluate, material, move_values
from knightly.select import BRILLIANT, SINGULAR, Graded, grade


def tmpcache(test: unittest.TestCase) -> SqliteCache:
    d = tempfile.TemporaryDirectory()
    test.addCleanup(d.cleanup)
    c = SqliteCache(Path(d.name) / "c.sqlite")
    test.addCleanup(c.close)
    return c


def board(*sans: str, fen: str = chess.STARTING_FEN) -> chess.Board:
    b = chess.Board(fen)
    for s in sans:
        b.push_san(s)
    return b


def value(b: chess.Board, san: str) -> int:
    """The material the side to move keeps after `san`, against what it has now."""
    return move_values(b)[b.parse_san(san).uci()] - material(b, b.turn)


def nag_if_only_good(b: chess.Board, san: str) -> int:
    """The NAG of `san` when it is the only good move (every other move loses a lot): !! when it is a sacrifice."""
    kept = move_values(b)
    uci = b.parse_san(san).uci()
    moves = [Graded(m, 0.0 if m == uci else 30.0, v) for m, v in kept.items()]
    graded = grade(moves, b.legal_moves.count(), Config(), material(b, b.turn), max(kept.values()))
    return next(g.nag for g in graded if g.move == uci)


class MaterialTest(unittest.TestCase):
    def test_hanging_and_defended(self):
        b = board(fen="4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1")
        self.assertEqual(value(b, "Qxd5"), 3)  # a loose knight
        b = board(fen="4k3/8/4p3/3n4/8/8/8/3QK3 w - - 0 1")
        self.assertEqual(value(b, "Qxd5"), -6)  # defended by the pawn: the queen for a knight

    def test_exchange_and_quiet_moves(self):
        b = board("e4", "d5")
        self.assertEqual(value(b, "exd5"), 0)  # Qxd5 takes back
        self.assertEqual(value(b, "Nf3"), -1)  # the e4 pawn is left hanging
        self.assertEqual(value(b, "Nc3"), 0)

    def test_en_passant_and_promotion(self):
        b = board(fen="4k3/3p4/8/4P3/8/8/8/4K3 b - - 0 1")
        b.push_san("d5")
        self.assertEqual(value(b, "exd6"), 1)
        b = board(fen="4k3/P7/8/8/8/8/8/4K3 w - - 0 1")
        self.assertEqual(value(b, "a8=Q"), 8)
        self.assertEqual(value(b, "a8=N"), 2)

    def test_check_must_be_answered(self):
        # Qxf2+ with the king able to take back: the queen for a pawn.
        b = board(fen="4k3/8/8/8/7q/8/5P2/4K3 b - - 0 1")
        self.assertEqual(value(b, "Qxf2+"), -8)
        # The bishop guards f2: the king can't take, it has to step aside (no standing pat in check).
        b = board(fen="4k3/8/8/2b5/7q/8/5P2/4K3 b - - 0 1")
        self.assertEqual(value(b, "Qxf2+"), 1)

    def test_mate_counts_as_material(self):
        b = board("e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6")
        self.assertEqual(value(b, "Qxf7#"), 1)  # the mate is worth only the pawn it takes

    def test_stalemate_ends_the_line(self):
        # Stalemated a queen down: scored by the material on the board, like every end.
        b = board(fen="k7/2Q5/8/8/8/8/8/7K b - - 0 1")
        self.assertEqual(evaluate(b), -9)

    def test_only_the_position_counts(self):
        a = board("Nf3", "Nf6", "Ng1", "Ng8")
        self.assertEqual(move_values(a), move_values(chess.Board()))
        # The move counters aren't part of the fen_key the values are cached under: they change nothing.
        late = chess.Board(chess.STARTING_FEN.replace(" 0 1", " 99 80"))
        self.assertEqual(move_values(late), move_values(chess.Board()))


class MaterialCacheTest(unittest.TestCase):
    def test_values_are_cached_per_version(self):
        cache = tmpcache(self)
        an = Analyser(Config(), cache)
        self.addCleanup(an.close)
        b = board("e4", "e5", "Nf3", "f6")
        key = fen_key(b.fen())
        self.assertIsNone(cache.get_materials(key, VERSION))
        values = an.material(b)
        self.assertEqual(values, move_values(b))
        self.assertEqual(cache.get_materials(key, VERSION), values)
        # A cached entry answers without searching (a doctored value comes back as stored).
        cache.put_materials(key, VERSION, {**values, "f3e5": 7})
        self.assertEqual(an.material(b)["f3e5"], 7)
        # An entry of another version (an older engine) is not used: computed again, stored under this version.
        cache.put_materials(key, VERSION - 1, {**values, "f3e5": 7})
        self.assertEqual(an.material(b), values)
        self.assertEqual(cache.get_materials(key, VERSION), values)

    def test_knight_for_a_pawn_is_a_sacrifice(self):
        # 1.e4 e5 2.Nf3 f6 3.Nxe5: fxe5 wins the knight for a pawn. The checks that follow (Qh5+) are not
        # searched, so the move stays a sacrifice: as the only good move it is !!.
        b = board("e4", "e5", "Nf3", "f6")
        self.assertEqual(value(b, "Nxe5"), -2)
        self.assertEqual(nag_if_only_good(b, "Nxe5"), BRILLIANT)

    def test_developing_move_is_no_sacrifice_but_taking_the_pawn_is(self):
        # 1.e4 e5 2.Bc4 Nf6 3.Nc3: White leaves e4 to Nxe4, but takes back with Nxe4: nothing is given up.
        b = board("e4", "e5", "Bc4", "Nf6")
        self.assertEqual(value(b, "Nc3"), 0)
        self.assertEqual(nag_if_only_good(b, "Nc3"), SINGULAR)
        # 3...Nxe4 is Black's sacrifice: a knight for a pawn after 4.Nxe4. The 4...d5 fork that wins the piece back
        # is a quiet move, not searched, so the move counts as a sacrifice: !! as the only good move.
        b.push_san("Nc3")
        self.assertEqual(value(b, "Nxe4"), -2)
        self.assertEqual(nag_if_only_good(b, "Nxe4"), BRILLIANT)


if __name__ == "__main__":
    unittest.main()
