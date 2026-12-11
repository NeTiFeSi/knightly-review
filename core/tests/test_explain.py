"""The `[%why]` text of each move of a card (explain.py): only facts of the lines (#96). Exact texts."""

import unittest

import chess
from helpers import WHITE_MATES, S
from knightly.explain import _fork, _gain, _positional, _reply, _settled, card_texts, facts
from knightly.model import CardSpec, Choice


def ch(move: str, score, *pv: str) -> Choice:
    return Choice(move=move, nag=0, score=score, pv=(move, *pv))


def card(played: Choice, *alternatives: Choice, motifs: tuple[str, ...] = ()) -> CardSpec:
    return CardSpec(fen_key="", ply=0, played=played, alternatives=list(alternatives), loss=1.0, motifs=list(motifs))


class FactsTest(unittest.TestCase):
    PAWNS = chess.Board("4k3/8/8/3p4/2P5/8/P7/4K3 w - - 0 1")  # cxd5 wins a pawn; a3 lets dxc4 take one

    def test_the_answer_that_takes_and_what_the_best_move_wins(self):
        texts = facts(
            self.PAWNS,
            card(ch("a2a3", S(-50, 100, 500, 400), "d5c4", "e1d2"), ch("c4d5", S(150, 500, 450, 50), "e8d7")),
        )
        self.assertEqual(
            texts["a2a3"], "After a3, the opponent answers dxc4, taking your pawn. You were better; now you are worse."
        )
        self.assertEqual(texts["c4d5"], "cxd5 wins a pawn.")

    def test_a_capture_taken_back_after_a_check_wins_nothing(self):
        # exd5 Bb4+: the answer checks, and exd5 follows a move later: an even trade, not a pawn won.
        root = chess.Board("rnbqkbnr/ppp2ppp/4p3/3p4/4P3/8/PPP2PPP/RNBQKBNR w KQkq - 0 3")
        texts = facts(root, card(ch("b1c3", S(0, 100, 800, 100), "g8f6"), ch("e4d5", S(30, 150, 750, 100), "f8b4")))
        self.assertEqual(texts["e4d5"], "")

    def test_a_pawn_lost_whatever_is_played_is_not_why(self):
        # h2 hangs to Bd6 before any move: a4 (answered by an even trade) loses it no more than a3 does.
        root = chess.Board("4k3/8/3b1n2/8/4P3/3P4/P6P/4K3 w - - 0 1")
        texts = facts(
            root, card(ch("a2a4", S(-20, 100, 700, 200), "f6e4", "d3e4"), ch("a2a3", S(0, 100, 800, 100), "e8d7"))
        )
        self.assertEqual(texts["a2a4"], "")

    def test_a_pawn_taken_whatever_is_played_is_not_why(self):
        root = chess.Board("4k3/8/3b4/8/8/8/P6P/4K3 w - - 0 1")
        texts = facts(root, card(ch("a2a3", S(-60, 50, 700, 250), "d6h2"), ch("a2a4", S(-50, 60, 700, 240), "d6h2")))
        self.assertEqual(texts["a2a3"], "")

    def test_a_tactic_that_wins_less_than_the_best_is_not_a_reason(self):
        # Rxd5 wins the knight (a tactic) but Qxh8 wins a rook: Rxd5's text would read as praise.
        root = chess.Board("k6r/8/8/3n4/8/8/1Q6/K2R4 w - - 0 1")
        texts = facts(root, card(ch("d1d5", S(300, 900, 100, 0), "a8b7"), ch("b2h8", S(900, 1000, 0, 0), "a8b7")))
        self.assertEqual(texts["d1d5"], "Rxd5 misses Qxh8+, which wins a rook and a knight.")  # no praise of Rxd5

    def test_a_castling_answer_attacks_with_its_rook(self):
        root = chess.Board("r3k2r/8/8/8/8/8/8/R3K1B1 w Qkq - 0 1")
        texts = facts(root, card(ch("g1d4", S(-300, 0, 100, 900), "e8c8"), ch("e1f2", S(0, 0, 1000, 0), "e8g8")))
        self.assertEqual(texts["g1d4"], "")  # the bishop can still move away: no material is lost on the line
        self.assertEqual(
            _reply(root, ch("g1d4", S(-300, 0, 100, 900), "e8c8"))[0],
            "After Bd4, the opponent answers O-O-O, attacking your bishop on d4.",
        )

    def test_a_free_capture_elsewhere_is_not_won_by_the_move(self):
        # Bxa6 is there whatever White plays: Kf1 hangs the knight, it wins no pawn.
        root = chess.Board("3q2k1/8/p7/8/3N4/8/4B3/4K3 w - - 0 1")
        texts = facts(
            root, card(ch("e1f1", S(-400, 0, 50, 950), "d8d4", "e2a6"), ch("d4f3", S(0, 100, 800, 100), "d8d1"))
        )
        self.assertTrue(
            texts["e1f1"].startswith("After Kf1, Qxd4 takes your knight and Bxa6 takes a pawn."), texts["e1f1"]
        )

    def test_a_capture_taken_back_by_a_lesser_piece_is_no_loss(self):
        # exd5 takes a knight; cxd5 takes back only the pawn: not "taking your pawn"
        root = chess.Board("4k3/8/2p5/3n2r1/4P3/8/3B4/4K3 w - - 0 1")
        texts = facts(root, card(ch("e4d5", S(100, 300, 500, 200), "c6d5"), ch("d2g5", S(900, 1000, 0, 0), "d5e3")))
        self.assertNotIn("taking your pawn", texts["e4d5"])  # Bxg5 was better, but exd5 lost nothing

    def test_a_trade_is_not_why_with_a_free_capture_elsewhere(self):
        root = chess.Board("6k1/1b6/8/p7/8/5N2/5PPP/R6K w - - 0 1")
        texts = facts(
            root, card(ch("h1g1", S(-100, 100, 600, 300), "b7f3", "g2f3"), ch("a1a5", S(0, 200, 700, 100), "b7f3"))
        )
        self.assertEqual(texts["h1g1"], "Kg1 misses Rxa5, which wins a pawn.")  # the trade is not the reason

    def test_a_piece_won_back_by_a_fork_is_not_lost(self):
        root = chess.Board("2k5/1pp5/p1b5/8/1n3K1P/1P2r3/6P1/2R5 b - - 0 1")
        texts = facts(
            root, card(ch("b4d3", S(0, 100, 800, 100), "f4e3", "d3c1"), ch("c8d7", S(0, 200, 700, 100), "f4e3"))
        )
        self.assertNotIn("taking your rook", texts["b4d3"])

    def test_an_answer_the_best_move_meets_too_is_not_why(self):
        root = chess.Board("4k3/p7/1q6/4p3/8/5N2/PP6/4K3 w - - 0 1")
        texts = facts(root, card(ch("a2a3", S(-300, 0, 100, 900), "b6b2"), ch("f3e5", S(-200, 0, 200, 800), "b6b2")))
        self.assertEqual(texts, {"a2a3": "", "f3e5": ""})

    def test_a_move_as_good_as_the_best_gets_no_reason(self):
        root = chess.Board("4k3/8/8/3p4/8/8/8/QN2K3 w - - 0 1")
        won = S(1000, 1000, 0, 0)
        texts = facts(root, card(ch("e1e2", S(0, 0, 1000, 0), "d5d4"), ch("a1a7", won), ch("b1c3", won, "d5d4")))
        self.assertEqual(texts["b1c3"], "")

    def test_a_pawn_hanging_before_the_best_move_is_not_its_loss(self):
        root = chess.Board("2k5/1pp5/p1b5/8/1n3K2/1P2r3/6PP/2R5 w - - 2 35")
        texts = facts(
            root, card(ch("h2h4", S(0, 300, 400, 300), "e3b3"), ch("f4e3", S(500, 800, 150, 50), "c6g2", "h2h4"))
        )
        self.assertEqual(texts["f4e3"], "Kxe3 wins a rook.")

    def test_a_piece_the_best_move_leaves_undefended_is_its_loss(self):
        root = chess.Board("4r3/6pk/7p/8/Q7/2b5/5PPP/N5K1 w - - 0 1")  # Bxa1 won nothing while the queen guarded a1
        texts = facts(root, card(ch("h2h3", S(-50, 100, 600, 300)), ch("a4e8", S(300, 800, 200, 0), "c3a1")))
        self.assertEqual(texts["a4e8"], "Qxe8 wins a rook for a knight.")

    def test_a_pinned_piece_attacks_nothing(self):
        root = chess.Board("4k3/8/4rp2/2N5/8/8/7P/4RK2 w - - 0 1")
        self.assertEqual(_reply(root, ch("h2h3", S(-300, 0, 100, 900), "e6e5")), ("", False))

    def test_a_piece_moved_where_it_is_taken_is_the_moves_loss(self):
        root = chess.Board("4k3/8/8/8/4n3/8/8/2B1K3 w - - 0 1")
        g = _gain(root, ch("c1g5", S(-300, 0, 100, 900), "e4g5"), chess.WHITE)
        self.assertFalse(g.answer_was_there)

    def test_a_pinned_piece_forks_nothing(self):
        root = chess.Board("4r1k1/8/8/n6b/8/8/4R3/4K3 w - - 0 1")
        self.assertEqual(_fork(root, ch("e2e5", S(0, 0, 1000, 0))), [])

    def test_a_move_that_wins_as_much_misses_nothing(self):
        root = chess.Board("4k3/8/8/3n4/8/2N5/8/3RK3 w - - 0 1")
        texts = facts(root, card(ch("d1d5", S(300, 800, 150, 50), "e8e7"), ch("c3d5", S(320, 820, 140, 40), "e8e7")))
        self.assertNotIn("misses", texts["d1d5"])

    def test_a_recapture_is_told_as_one(self):
        root = chess.Board("4k3/8/8/3p4/2P5/1P6/8/4K3 b - - 0 1")
        root.push_uci("d5c4")  # the opponent has just taken on c4
        texts = facts(root, card(ch("b3c4", S(0, 100, 800, 100), "e8d7"), ch("e1d2", S(-90, 50, 600, 350), "c4b3")))
        self.assertEqual(texts["b3c4"], "bxc4 recaptures on c4.")

    def test_an_answer_attacking_a_piece_that_cannot_stay(self):
        # a3? e4: the pawn attacks the knight on f3 (defended, but by more than a pawn is worth).
        root = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/8/5N2/PPPPPPPP/RNBQKB1R w KQkq - 0 2")
        texts = facts(
            root, card(ch("a2a3", S(-20, 200, 500, 300), "e5e4", "f3d4"), ch("b1c3", S(30, 300, 500, 200), "g8f6"))
        )
        self.assertEqual(texts["a2a3"], "After a3, the opponent answers e4, attacking your knight on f3.")

    def test_a_quiet_line_gets_no_text(self):
        best = ch("e2e4", S(30, 300, 500, 200), "e7e5", "g1f3", "b8c6")
        other = ch("h2h4", S(-40, 150, 500, 350), "e7e5", "g2g3", "d7d5")
        self.assertEqual(facts(chess.Board(), card(other, best)), {"h2h4": "", "e2e4": ""})

    def test_a_recapture_is_not_told_as_taking(self):
        # cxd5 exd5: the exchange is even; the answer takes back, which says nothing about the move.
        root = chess.Board("4k3/8/4p3/3p4/2P5/8/P7/4K3 w - - 0 1")
        texts = facts(root, card(ch("c4d5", S(-10, 200, 500, 300), "e6d5"), ch("a2a3", S(0, 200, 550, 250), "e8d7")))
        self.assertEqual(texts["c4d5"], "")

    def test_the_best_move_names_its_motif_when_the_card_names_it(self):
        root = chess.Board("4k3/8/8/3q4/8/8/8/3QK3 w - - 0 1")
        moves = (ch("e1f2", S(-40, 150, 500, 350), "d5d1"), ch("d1d5", S(900, 1000, 0, 0)))
        self.assertEqual(
            facts(root, card(*moves, motifs=("fork", "pin")))["d1d5"], "Qxd5 wins a queen. The idea: a fork."
        )
        self.assertEqual(facts(root, card(*moves, motifs=("quiet-move",)))["d1d5"], "Qxd5 wins a queen.")
        named = facts(root, card(*moves, motifs=("hanging-piece", "trapped-piece")))["d1d5"]
        self.assertEqual(named, "Qxd5 wins a queen. The idea: a trapped piece.")

    def test_a_motif_alone_is_no_reason(self):
        moves = (ch("h2h4", S(-40, 150, 500, 350), "e7e5"), ch("e2e4", S(30, 300, 500, 200), "e7e5"))
        self.assertEqual(facts(chess.Board(), card(*moves, motifs=("fork",)))["e2e4"], "")


class PromotionTest(unittest.TestCase):
    def test_a_promotion_is_not_a_piece_won(self):
        root = chess.Board("8/P6k/8/8/8/8/8/7K w - - 0 1")
        texts = facts(root, card(ch("h1g2", S(0, 0, 1000, 0), "h7g6"), ch("a7a8q", S(900, 1000, 0, 0), "h7g7")))
        self.assertEqual(texts["a7a8q"], "a8=Q promotes your pawn to a queen.")  # not "wins a queen"

    def test_a_promoted_piece_that_is_taken_was_a_pawn(self):
        root = chess.Board("r6k/1P6/8/8/8/8/8/7K w - - 0 1")
        texts = facts(root, card(ch("b7b8q", S(-50, 0, 900, 100), "a8b8"), ch("h1g2", S(0, 0, 1000, 0), "a8b8")))
        self.assertEqual(texts["b7b8q"], "b8=Q+ loses a pawn.")

    def test_a_promotion_that_takes_counts_what_it_takes(self):
        root = chess.Board("7k/8/8/8/8/8/1p6/R6K w - - 0 1")
        texts = facts(root, card(ch("h1g2", S(-900, 0, 0, 1000), "b2a1q"), ch("a1b1", S(0, 0, 1000, 0), "h8g7")))
        self.assertTrue(
            texts["h1g2"].startswith("After Kg2, the opponent answers bxa1=Q, taking your rook"), texts["h1g2"]
        )


class TacticTest(unittest.TestCase):
    def test_a_hanging_piece_is_named(self):
        # Bh6?? and the bishop on f8 (or the knight on g8) takes it: nothing takes back.
        root = chess.Board("rnbqkbnr/pppppp1p/6p1/8/8/3P4/PPP1PPPP/RNBQKBNR w KQkq - 0 1")
        texts = facts(root, card(ch("c1h6", S(-300, 20, 80, 900), "f8h6"), ch("e2e4", S(30, 300, 500, 200))))
        self.assertTrue(
            texts["c1h6"].startswith("After Bh6, the opponent answers Bxh6, taking your bishop"), texts["c1h6"]
        )

    def test_a_mate_against_on_a_normal_card_is_named(self):
        # Black to move; the alternative Nf6 walks into Qxf7# (the card is not about the mate: the move played is not
        # mated). Its own text names the mate.
        root = chess.Board()
        for s in ["e4", "e5", "Qh5", "Nc6", "Bc4"]:
            root.push_san(s)
        texts = facts(root, card(ch("g7g6", S(-30, 200, 500, 300)), ch("g8f6", WHITE_MATES, "h5f7")))
        self.assertEqual(texts["g8f6"], "After Nf6 you are mated in 1.")

    def test_a_card_with_one_move_has_nothing_to_compare(self):
        self.assertEqual(facts(chess.Board(), card(ch("e2e4", S(30, 300, 500, 200)))), {"e2e4": ""})


class PlainTest(unittest.TestCase):
    def test_a_move_without_a_fact_gets_its_win_rate_and_line(self):
        root = chess.Board("4k3/p7/1q6/4p3/8/5N2/PP6/4K3 w - - 0 1")
        texts = card_texts(
            root, card(ch("a2a3", S(-300, 0, 100, 900), "b6b2"), ch("f3e5", S(-200, 0, 200, 800), "b6b2"))
        )
        self.assertEqual(texts["a2a3"], "a3 loses 5% win rate. The engine's line: a3 Qxb2.")
        self.assertEqual(texts["f3e5"], "Nxe5 keeps a 10% win rate. The engine's line: Nxe5 Qxb2.")

    def test_eighty_takes_an(self):
        root = chess.Board("4k3/p7/1q6/4p3/8/5N2/PP6/4K3 w - - 0 1")
        texts = card_texts(root, card(ch("f3e5", S(300, 800, 50, 150)), ch("a2a3", S(0, 300, 400, 300))))
        self.assertTrue(texts["f3e5"].startswith("Nxe5 keeps an 82% win rate."), texts["f3e5"])

    def test_a_fact_is_kept(self):
        root = chess.Board("rnbqkbnr/pppppp1p/6p1/8/8/3P4/PPP1PPPP/RNBQKBNR w KQkq - 0 1")
        texts = card_texts(root, card(ch("c1h6", S(-300, 20, 80, 900), "f8h6"), ch("e2e4", S(30, 300, 500, 200))))
        self.assertTrue(
            texts["c1h6"].startswith("After Bh6, the opponent answers Bxh6, taking your bishop"), texts["c1h6"]
        )


class PositionalTest(unittest.TestCase):
    def texts(self, fen: str, best: str) -> str:
        root = chess.Board(fen)
        quiet = next(m.uci() for m in root.legal_moves if m.uci() != best and not root.is_capture(m))
        return facts(root, card(ch(quiet, S(-100, 100, 600, 300)), ch(best, S(0, 200, 700, 100))))[best]

    def test_castling(self):
        self.assertEqual(self.texts("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", "e1g1"), "O-O castles your king.")

    def test_developing(self):
        self.assertEqual(self.texts(chess.STARTING_FEN, "g1f3"), "Nf3 develops your knight.")

    def test_an_open_file(self):
        self.assertEqual(
            self.texts("4k3/pp4pp/8/8/8/8/PP4PP/R3K3 w - - 0 1", "a1d1"), "Rd1 puts your rook on the open d-file."
        )

    def test_a_knight_in_the_center(self):
        self.assertEqual(self.texts("4k3/8/8/8/8/5N2/3P4/4K3 w - - 0 1", "f3e5"), "Ne5 puts your knight in the center.")

    def test_a_knight_a_pawn_chases_is_not_centered(self):
        move = ch("b4d5", S(0, 200, 700, 100))
        self.assertEqual(_positional(chess.Board("4k3/8/2p5/8/1N2P3/8/8/4K3 w - - 0 1"), move), "")  # c6 takes it
        self.assertEqual(
            _positional(chess.Board("4k3/8/8/8/1N2P3/8/8/4K3 w - - 0 1"), move), "Nd5 puts your knight in the center."
        )

    def test_a_passed_pawn(self):
        self.assertEqual(self.texts("4k3/8/8/8/3P4/8/8/4K3 w - - 0 1", "d4d5"), "d5 pushes your passed pawn to d5.")


class LineTest(unittest.TestCase):
    """What the best move's line wins a few moves on, where its own captures win nothing (2400-g60, b2-1000-g5)."""

    def texts(self, fen: str, *pv: str) -> dict[str, str]:
        root = chess.Board(fen)
        quiet = next(m.uci() for m in root.legal_moves if m.uci() != pv[0] and not root.is_capture(m))
        worse, better = S(-100, 100, 600, 300), S(0, 200, 700, 100)  # White's side
        if root.turn == chess.BLACK:
            worse, better = better, worse
        return facts(root, card(ch(quiet, worse), ch(pv[0], better, *pv[1:])))

    def test_a_piece_the_line_wins_is_told(self):
        fen = "8/5k2/3bpp2/2P3p1/3PK3/1r1N3P/8/2R5 b - - 0 38"
        pv = ("f6f5", "e4e3", "d6f4", "e3e2", "b3d3", "e2d3", "f4c1", "d3c3", "c1f4")
        self.assertEqual(self.texts(fen, *pv)["f6f5"], "f5+ wins a knight.")

    def test_no_positional_fact_when_the_line_gives_up_a_piece(self):
        fen = "r3k2r/pp1b1ppp/8/3qp3/8/P1Q5/1P2NPPP/R4RK1 w kq - 0 19"
        pv = ("a1d1", "d5b5", "a3a4", "b5e2", "f1e1", "e2g4", "c3e5", "d7e6", "h2h3")
        self.assertEqual(self.texts(fen, *pv)["a1d1"], "")

    def test_a_count_the_other_side_can_still_change_is_not_settled(self):
        self.assertFalse(_settled(chess.Board("q3k3/8/8/8/8/8/8/K6R w - - 0 1")))  # Qxh1 is there for Black
        self.assertTrue(_settled(chess.Board("4k3/8/8/8/8/8/8/K6R w - - 0 1")))

    def test_a_forking_piece_that_is_taken_forks_nothing(self):
        root = chess.Board("r2bk3/2r5/8/3N4/8/8/8/4K3 w - - 0 1")  # Nxc7+ attacks the king and a8; Bxc7 takes it
        self.assertEqual(_fork(root, ch("d5c7", S(500, 1000, 0, 0))), [])

    def test_a_short_line_is_not_counted(self):
        fen = "8/5k2/3bpp2/2P3p1/3PK3/1r1N3P/8/2R5 b - - 0 38"
        self.assertEqual(self.texts(fen, "f6f5", "e4e3", "d6f4")["f6f5"], "f5+ pushes your passed pawn to f5.")


if __name__ == "__main__":
    unittest.main()
