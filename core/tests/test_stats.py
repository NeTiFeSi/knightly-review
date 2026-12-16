"""Statistics over annotated games."""

import io
import tempfile
import unittest
from pathlib import Path

import chess
import chess.pgn
from helpers import SICILIAN, game_from
from knightly import moveinfo, pgnfiles, stats
from test_tree import BLUNDER, annotate


def game(pgn):
    return chess.pgn.read_game(io.StringIO(pgn))


def of(pgn, mine=chess.WHITE):
    s = stats.Stats()
    s.add(game(pgn), mine)
    return s.result()


class Precision(unittest.TestCase):
    PGN = "1. e4 { [%kr loss=0] } 1... e5 { [%kr loss=0] } 2. Nf3 $2 { [%kr loss=15] } 2... Nc6 { [%kr loss=1] } *"

    def test_split_by_side(self):
        r = of(self.PGN)
        self.assertEqual(r["you"]["all"]["precision"], [50, 2])
        self.assertEqual(r["them"]["all"]["precision"], [100, 2])
        self.assertEqual(of(self.PGN, chess.BLACK)["you"], r["them"])

    def test_by_piece_square_colour_and_phase(self):
        you = of(self.PGN)["you"]
        self.assertEqual(you["piece:knight"]["precision"], [0, 1])
        self.assertEqual(you["piece:pawn"]["precision"], [100, 1])
        self.assertEqual(you["from:white:g1"], you["to:white:f3"])
        self.assertEqual(you["color:white"]["precision"], [50, 2])
        self.assertEqual(you["phase:opening"]["precision"], [50, 2])

    def test_accuracy(self):
        self.assertEqual(of(self.PGN)["you"]["piece:pawn"]["accuracy"], [100, 1])


class Pieces(unittest.TestCase):
    def test_bishops_by_square_colour(self):
        board = chess.Board()
        self.assertEqual(stats.piece(board, chess.Move.from_uci("f1c4")), "bishop_light")
        self.assertEqual(stats.piece(board, chess.Move.from_uci("c1f4")), "bishop_dark")


class Recall(unittest.TestCase):
    def test_miss_counts_for_the_best_moves_piece(self):
        you = of("1. e4 $2 { [%kr loss=15] [%best g1f3 2] } *")["you"]
        self.assertEqual(you["piece:knight"]["critical"], [0, 1])
        self.assertNotIn("all", you["piece:pawn"])

    def test_hit_counts_for_the_move_played(self):
        you = of("1. e4 $1 { [%kr loss=1] [%best g1f3 3] } *")["you"]
        self.assertEqual(you["piece:pawn"]["all"], [100, 1])
        self.assertNotIn("critical", you["piece:pawn"])
        self.assertNotIn("piece:knight", you)

    def test_punishing(self):
        them = of("1. f3 $4 { [%kr loss=30] } 1... e5 $1 { [%kr loss=0] [%best e7e5 4] } *")["them"]
        self.assertEqual(them["all"]["punish"], [100, 1])
        calm = of("1. f3 $6 { [%kr loss=6] } 1... e5 $1 { [%kr loss=0] [%best e7e5 4] } *")["them"]
        self.assertNotIn("punish", calm["all"])

    def test_no_recall_when_every_move_holds_or_nothing_is_recorded(self):
        for comment in ("[%kr loss=0] [%best e2e4 0]", "[%kr loss=0]"):
            self.assertNotIn("all", of("1. e4 { " + comment + " } *")["you"]["all"])


class Recorded(unittest.TestCase):
    def test_the_annotator_records_the_best_move_on_the_games_moves_only(self):
        annotated = annotate("1. f3 *", BLUNDER)
        best, good = moveinfo.read_best(annotated.variations[0].comment)
        self.assertEqual((best.uci(), good), ("e2e4", 2))
        for alt in annotated.variations[1:]:
            self.assertIsNone(moveinfo.read_best(alt.comment))


class Folder(unittest.TestCase):
    def test_only_the_games_of_the_accounts(self):
        with tempfile.TemporaryDirectory() as d:
            for white in ("Me", "someone"):
                head = f'[White "{white}"]\n[Black "other"]\n\n'
                game_ = game_from(SICILIAN, white=True, id=white)
                Path(d, pgnfiles.name(game_)).write_text(head + "1. e4 { [%kr loss=0] } (1. d4) *\n")
            r = stats.of_folder(Path(d), ["me"])
        self.assertEqual(r["games"], 1)


if __name__ == "__main__":
    unittest.main()
