"""Solution trees (follow.py, #81): which positions of a mistake's lines become notes, and what the cards show.

White solves from the start position, unless a test says otherwise; the puzzle's answer is 1. e4 and its best Win%
(the reference) 52. The scenarios are named after the issue's validation list (A1, B1, …)."""

from __future__ import annotations

import unittest
from unittest import mock

import chess
from helpers import FakeAnalyser, S, board_at, score_for
from knightly import follow
from knightly.cache import fen_key
from knightly.config import Config
from knightly.follow import Tree, _Ctx, _Look
from knightly.model import CardSpec, Choice, Eval, Line, Score
from knightly.select import GOOD, MISTAKE, Graded
from knightly.stages.build import pick_mistake


def ev(*lines, depth=20):
    """An Eval from (PV, score) pairs, best first; a PV is its UCI moves separated by spaces."""
    return Eval(depth, [Line(sc, pv.split()) for pv, sc in lines])


def key(*moves):
    return fen_key(board_at(list(moves), len(moves)).fen())


def mate(n):
    """White's view: White mates in n (n > 0), or is mated in -n."""
    return Score(mate=n, wdl=(1000, 0, 0) if n > 0 else (0, 0, 1000))


def drawn(white_pct, draws=600):
    """A score with `draws` per mille of draws whose expected score for White is `white_pct`."""
    w = round(white_pct * 10 - draws / 2)
    return S(0, w, draws, 1000 - w - draws)


E4, E4E5, E4C5 = key("e2e4"), key("e2e4", "e7e5"), key("e2e4", "c7c5")
ONLY_MOVE = ev(("g1f3", score_for(52)), ("f1c4", score_for(41)))  # the second loses 11: an only move


def cfg(**build) -> Config:
    return Config.from_dict({"build": build})


class TreeTest(unittest.TestCase):
    def grow(self, table, ref=52.0, config=None, answers=("e2e4",), mate_puzzle=False):
        card = CardSpec(
            fen_key=fen_key(chess.STARTING_FEN),
            ply=0,
            played=Choice("a2a3", MISTAKE, score_for(40)),
            alternatives=[Choice(m, GOOD, score_for(ref)) for m in answers],
            loss=10,
            mate=mate_puzzle,
        )
        an = FakeAnalyser(table=table)
        tree = Tree(an, config or Config(), protected={fen_key(chess.STARTING_FEN)})
        tree.grow(chess.Board(), card, chess.WHITE)
        return tree, an

    @staticmethod
    def notes(tree):
        """fen key -> the accepted moves, of each note found."""
        return {fen_key(d.fen): d.good for d in tree.decisions}


class OurTurnTest(TreeTest):
    def test_e1_an_only_move_is_a_note_and_the_line_goes_on(self):
        x2 = key("e2e4", "e7e5", "g1f3", "b8c6")
        table = {
            E4: ev(("e7e5", score_for(52))),
            E4E5: ONLY_MOVE,
            key("e2e4", "e7e5", "g1f3"): ev(("b8c6", score_for(52))),
            x2: ev(("f1c4", score_for(52)), ("a2a3", score_for(40))),
        }
        tree, _ = self.grow(table)
        self.assertEqual(self.notes(tree), {E4E5: ["g1f3"], x2: ["f1c4"]})
        d = next(d for d in tree.decisions if fen_key(d.fen) == E4E5)
        self.assertEqual((d.before_fen, d.reply.move, d.depth), (board_at(["e2e4"], 1).fen(), "e7e5", 2))

    def test_e2_one_accepted_move_that_is_no_only_move_is_left_out(self):
        table = {E4: ev(("e7e5", score_for(52))), E4E5: ev(("g1f3", score_for(52)), ("f1c4", score_for(47)))}
        tree, an = self.grow(table)
        self.assertEqual(tree.decisions, [])
        self.assertNotIn(E4E5, an.searched)  # the probe alone tells it

    def test_e4_two_accepted_moves_without_convergence_are_a_leaf(self):
        table = {
            E4: ev(("e7e5", score_for(52))),
            E4E5: ev(("g1f3 b8c6", score_for(52)), ("f1c4 g8f6", score_for(50)), ("a2a3", score_for(40))),
        }
        tree, an = self.grow(table)
        self.assertEqual(tree.decisions, [])
        self.assertIn(E4E5, an.searched)  # the full search: every move's PV

    def test_e5_a_refused_second_line_takes_no_part(self):
        table = {
            E4: ev(("e7e5", score_for(52))),
            E4E5: ev(("g1f3 b8c6 f1c4", score_for(52)), ("f1c4 b8c6 g1f3", score_for(48))),
        }
        tree, _ = self.grow(table)
        self.assertEqual(tree.decisions, [])


class OpponentAndCutsTest(TreeTest):
    def test_b1_replies_within_one_percent_are_followed(self):
        table = {
            E4: ev(("e7e5", score_for(52)), ("c7c5", score_for(52.6)), ("d7d6", score_for(54))),
            E4E5: ONLY_MOVE,
            E4C5: ONLY_MOVE,
            key("e2e4", "d7d6"): ONLY_MOVE,
        }
        tree, _ = self.grow(table)
        self.assertEqual(set(self.notes(tree)), {E4E5, E4C5})  # ...d6 is 2 worse for Black: not followed

    def test_c1_the_first_reply_drawish_makes_its_siblings_leaves(self):
        table = {
            E4: ev(("e7e5", score_for(52)), ("c7c5", score_for(52.5))),
            E4E5: ev(("g1f3", drawn(52)), ("f1c4", score_for(41))),
            E4C5: ONLY_MOVE,
        }
        tree, _ = self.grow(table)
        self.assertEqual(tree.decisions, [])
        self.assertEqual(tree.reasons[E4E5], "A draw with best play.")

    def test_c2_a_later_reply_drawish_is_a_leaf_alone(self):
        table = {
            E4: ev(("e7e5", score_for(52)), ("c7c5", score_for(52.5))),
            E4E5: ONLY_MOVE,
            E4C5: ev(("g1f3", drawn(52)), ("f1c4", score_for(41))),
        }
        tree, _ = self.grow(table)
        self.assertEqual(set(self.notes(tree)), {E4E5})

    def test_c3_draws_exactly_half_is_not_drawish(self):
        table = {E4: ev(("e7e5", score_for(52))), E4E5: ev(("g1f3", drawn(52, 500)), ("f1c4", score_for(41)))}
        tree, _ = self.grow(table)
        self.assertEqual(set(self.notes(tree)), {E4E5})

    def test_c4_the_mistakes_positions_are_never_cut_as_drawish(self):
        table = {E4: ev(("e7e5", drawn(52)))}
        an = FakeAnalyser(table=table)
        ctx = _Ctx(chess.WHITE, 0, 52.0, (52.0,))
        board = board_at(["e2e4"], 1)
        self.assertEqual(Tree(an, Config())._status(board, ctx)[0], follow.CUT)
        self.assertEqual(Tree(an, Config(), protected={E4})._status(board, ctx)[0], "")

    def test_c5_drawish_after_our_move(self):
        table = {E4: ev(("e7e5", drawn(52)), ("c7c5", drawn(52.5))), E4E5: ONLY_MOVE}
        tree, _ = self.grow(table)
        self.assertEqual(tree.decisions, [])
        start = chess.Board()
        (e4,) = tree.fill(start, [Choice("e2e4", GOOD, score_for(52))])
        self.assertEqual([c.move for c in e4.children], ["e7e5", "c7c5"])  # the replies stay on the card
        self.assertEqual(e4.comment, "A draw with best play.")

    def test_d1_a_later_reply_that_deviates_is_a_leaf(self):
        table = {
            E4: ev(("e7e5", score_for(52)), ("c7c5", score_for(52.5))),
            E4E5: ev(("g1f3", score_for(51)), ("f1c4", score_for(40))),  # 1 from the reference: on
            E4C5: ev(("g1f3", score_for(48.5)), ("f1c4", score_for(37))),  # 3.5: cut
        }
        tree, _ = self.grow(table)
        self.assertEqual(set(self.notes(tree)), {E4E5})

    def test_d2_the_first_reply_deviating_makes_its_siblings_leaves(self):
        table = {
            E4: ev(("c7c5", score_for(51.8)), ("e7e5", score_for(52))),
            E4E5: ONLY_MOVE,
            E4C5: ev(("g1f3", score_for(48.5)), ("f1c4", score_for(37))),
        }
        tree, _ = self.grow(table)
        self.assertEqual(tree.decisions, [])

    def test_d3_d4_a_deviation_after_our_move_either_way(self):
        for best in (56, 48.4):
            table = {E4: ev(("e7e5", score_for(best))), E4E5: ONLY_MOVE}
            tree, _ = self.grow(table)
            self.assertEqual(tree.decisions, [], best)

    def test_d5_d6_root_and_best_so_far(self):
        an = FakeAnalyser(table={E4: ev(("e7e5", score_for(50.5)))})
        board = board_at(["e2e4"], 1)
        path = _Ctx(chess.WHITE, 0, 52.0, (52.0, 54.0))
        self.assertEqual(Tree(an, Config())._status(board, path)[0], "")  # 1.5 from the root
        self.assertEqual(Tree(an, cfg(deviation_mode="best_so_far"))._status(board, path)[0], follow.CUT)  # 3.5
        # Only the ancestors count: a sibling branch that reached 58 is not on the path.
        an = FakeAnalyser(table={E4: ev(("e7e5", score_for(50)))})
        ancestors = _Ctx(chess.WHITE, 0, 52.0, (52.0, 51.0))
        self.assertEqual(Tree(an, cfg(deviation_mode="best_so_far"))._status(board, ancestors)[0], "")

    def test_d7_the_punishments_reference_is_the_punishers(self):
        after = board_at(["e2e4"], 1)  # Black punishes; its best scores 60 % for Black
        x = key("e2e4", "e7e5", "g1f3")
        for white_best, notes in ((44, set()), (41, {x})):  # Black's view: 56 (cut) and 59
            table = {
                E4E5: ev(("g1f3", score_for(white_best))),
                x: ev(("b8c6", score_for(41)), ("a7a6", score_for(55))),  # Black's only move
            }
            card = CardSpec(E4, 1, Choice("e7e5", GOOD, score_for(40)), [], 0.0)
            tree = Tree(FakeAnalyser(table=table), Config(), protected={E4})
            tree.grow(after.copy(), card, chess.BLACK, include_played=True)
            self.assertEqual(set(self.notes(tree)), notes)


class StopsTest(TreeTest):
    def test_h1_a_mate_seen_ends_the_line(self):
        tree, _ = self.grow({E4: ev(("e7e5", mate(3)), ("c7c5", mate(3)))})
        self.assertEqual(tree.decisions, [])
        (e4,) = tree.fill(chess.Board(), [Choice("e2e4", GOOD, score_for(52))])
        self.assertEqual(e4.comment, "Mate in 3 according to Stockfish.")

    def test_h2_a_decided_position_ends_the_line(self):
        tree, an = self.grow({E4: ev(("e7e5", score_for(20)), ("c7c5", score_for(24))), E4E5: ONLY_MOVE}, ref=20)
        self.assertEqual(tree.decisions, [])
        self.assertEqual(tree.reasons[E4], "The game is decided: Black is winning.")
        self.assertIn(E4, an.searched)  # `decided` True needs every move

    def test_h3_a_draw_by_rule_ends_the_line(self):
        b = chess.Board()
        for m in ["g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1", "f6g8"]:
            b.push_uci(m)
        tree = Tree(FakeAnalyser(table={}), Config())
        self.assertEqual(tree._status(b, _Ctx(chess.WHITE, 0, 50.0, (50.0,)))[0], follow.STOP)
        self.assertEqual(tree.reasons[fen_key(b.fen())], "Draw by threefold repetition.")
        b.pop()
        (back,) = tree.fill(b, [Choice("f6g8", GOOD, score_for(50))])
        self.assertEqual((back.comment, back.children), ("Draw by threefold repetition.", []))

    def test_h4_the_ply_limit(self):
        table = {E4: ev(("e7e5", score_for(52))), E4E5: ONLY_MOVE}
        self.assertEqual(set(self.notes(self.grow(table)[0])), {E4E5})
        self.assertEqual(self.grow(table, config=Config.from_dict({"tree_max_plies": 2}))[0].decisions, [])


class ConvergeTest(unittest.TestCase):
    """`_converge` on lines whose PVs are names of positions (`_positions` reads them as they are)."""

    def region(self, *lines, tolerance=0):
        """`lines`: (loss, 'P1 P2 …') best first; the first moves are m0, m1, …"""
        graded = [Graded(f"m{i}", loss, 0) for i, (loss, _) in enumerate(lines)]
        by_move = {f"m{i}": Line(score_for(50), pv.split()) for i, (_, pv) in enumerate(lines)}
        with mock.patch.object(follow, "_positions", lambda board, moves: moves):
            return follow._converge(chess.Board(), _Look(graded, by_move), tolerance)

    def test_f1_a_forbidden_position_is_never_a_target(self):
        r = self.region((0, "a1 b1 X1 Y1 Z1"), (2, "a2 b2 X1 Y1 Z1"), (13, "c X1"))
        self.assertEqual((r.lines, r.target), (["m0", "m1"], {"m0": "Y1", "m1": "Y1"}))
        self.assertEqual(r.limit, {"Y1": 4})

    def test_f2_the_nearest_shared_position(self):
        r = self.region((0, "a1 b1 X1 Y1 Z1"), (2, "a2 b2 X1 Y1 Z1"))
        self.assertEqual((r.target, r.limit), ({"m0": "X1", "m1": "X1"}, {"X1": 3}))
        r = self.region((0, "a1 X1 b1 Y1"), (2, "a2 b2 X1 Y1"))  # met at different plies: the deepest of them
        self.assertEqual((r.target, r.limit), ({"m0": "X1", "m1": "X1"}, {"X1": 3}))

    def test_f3_f4_a_later_line_targets_what_it_shares_with_every_earlier_one(self):
        lines = [(0, "a1 b1 X1 Y1 Z1"), (2, "a2 b2 X1 Y1 Z1"), (2.5, "a3 Y1 Z1"), (2.8, "a4 X1"), (2.9, "a5 Z1")]
        r = self.region(*lines)
        self.assertEqual(r.lines, ["m0", "m1", "m2", "m4"])  # m3 shares no position with line 3
        self.assertEqual(r.target, {"m0": "X1", "m1": "X1", "m2": "Y1", "m4": "Z1"})

    def test_f5_refused_lines_neither_take_part_nor_forbid(self):
        r = self.region((0, "a1 b1 X1 Y1"), (2, "a2 b2 X1 Y1"), (7, "c X1"))
        self.assertEqual((r.lines, r.target["m0"]), (["m0", "m1"], "X1"))

    def test_f6_the_limit_and_the_tolerance(self):
        lines = ((0, "a b c T"), (2, "d e f g h T"))
        self.assertEqual(self.region(*lines).limit, {"T": 6})
        self.assertEqual(self.region(*lines, tolerance=2).limit, {"T": 8})

    def test_line_two_sharing_nothing_is_no_convergence(self):
        self.assertIsNone(self.region((0, "a b c"), (1, "d e f"), (2, "g b")))


# The convergence of the run tests: at X (after 1. e4 e5), Nf3 and Bc4 first meet at Y1 (Nf3 Nc6 Bc4 Nf6 in either
# order, White to move): the target, 4 plies away.
NF3_LINE = "g1f3 b8c6 f1c4 g8f6 b1c3"
BC4_LINE = "f1c4 g8f6 g1f3 b8c6 b1c3"
P1, Q1 = key("e2e4", "e7e5", "g1f3"), key("e2e4", "e7e5", "g1f3", "b8c6")
P2, G1 = key("e2e4", "e7e5", "f1c4"), key("e2e4", "e7e5", "f1c4", "g8f6")
X1 = key("e2e4", "e7e5", "g1f3", "b8c6", "f1c4")  # ...Nf6 reaches Y1
X2 = key("e2e4", "e7e5", "f1c4", "g8f6", "g1f3")  # ...Nc6 reaches Y1
Y1 = key("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6")
P1N = key("e2e4", "e7e5", "g1f3", "g8f6")  # ...Nf6 instead of ...Nc6: Bc4 transposes to X2


def run_table(nf3=NF3_LINE, bc4=BC4_LINE):
    return {
        E4: ev(("e7e5", score_for(52))),
        E4E5: ev((nf3, score_for(52)), (bc4, score_for(50)), ("d2d4 e5d4", score_for(47))),
        P1: ev(("b8c6", score_for(52)), ("d7d6", score_for(55))),
        Q1: ev(("f1c4", score_for(52)), ("d2d4", score_for(51.5)), ("a2a3", score_for(45))),
        X1: ev(("g8f6", score_for(52)), ("f8c5", score_for(52.3)), ("d7d6", score_for(56))),
        P2: ev(("g8f6", score_for(52)), ("d7d6", score_for(56))),
        G1: ev(("g1f3", score_for(52)), ("d2d3", score_for(51.5)), ("a2a3", score_for(45))),
        X2: ev(("b8c6", score_for(52)), ("f8c5", score_for(52.3)), ("d7d6", score_for(56))),
    }


class RunTest(TreeTest):
    def test_f1_target_on_our_turn(self):
        tree, an = self.grow(run_table())
        self.assertEqual(self.notes(tree), {E4E5: ["g1f3", "f1c4"], Q1: ["f1c4"], G1: ["g1f3"]})
        self.assertEqual(tree.only, {X1: ["g8f6"], X2: ["b8c6"]})
        self.assertNotIn(Y1, an.probed + an.searched)  # nothing after the target
        q1 = board_at(["e2e4", "e7e5", "g1f3", "b8c6"], 4)
        (bc4,) = tree.fill(q1, [Choice("f1c4", GOOD, score_for(52))])
        self.assertEqual([c.move for c in bc4.children], ["g8f6"])  # ...Bc5 is as good, but only ...Nf6 reaches Y1
        x = board_at(["e2e4", "e7e5"], 2)
        (nf3,) = tree.fill(x, [Choice("g1f3", GOOD, score_for(52))])
        self.assertEqual([c.move for c in nf3.children], ["b8c6"])

    def test_f2_target_on_the_opponents_turn(self):
        # Nf3 Nc6 Bc4 and Bc4 Nc6 Nf3 first meet at X1, Black to move.
        table = run_table("g1f3 b8c6 f1c4 g8f6", "f1c4 b8c6 g1f3 g8f6")
        g1 = key("e2e4", "e7e5", "f1c4", "b8c6")
        table[P2] = ev(("b8c6", score_for(52)), ("d7d6", score_for(56)))
        table[g1] = ev(("g1f3", score_for(52)), ("d2d3", score_for(51.5)), ("a2a3", score_for(45)))
        tree, an = self.grow(table)
        self.assertEqual(self.notes(tree), {E4E5: ["g1f3", "f1c4"], Q1: ["f1c4"], g1: ["g1f3"]})
        self.assertEqual(tree.only, {})
        self.assertNotIn(X1, an.probed + an.searched)  # nothing at or after the target
        q1 = board_at(["e2e4", "e7e5", "g1f3", "b8c6"], 4)
        (bc4,) = tree.fill(q1, [Choice("f1c4", GOOD, score_for(52))])
        self.assertEqual([c.move for c in bc4.children], ["g8f6", "f8c5"])  # the replies at the target, as leaves

    def test_g1_the_opponent_leaves_the_pv_and_still_reaches_the_target(self):
        table = run_table()
        table[P1] = ev(("b8c6", score_for(52)), ("g8f6", score_for(52.2)), ("d7d6", score_for(55)))
        table[P1N] = ev(("f1c4", score_for(52)), ("a2a3", score_for(45)))
        tree, _ = self.grow(table)
        self.assertEqual(self.notes(tree)[P1N], ["f1c4"])

    def test_g2_a_reply_that_does_not_reach_the_target_is_pruned(self):
        table = run_table()
        table[P1] = ev(("b8c6", score_for(52)), ("g8f6", score_for(52.2)), ("d7d6", score_for(55)))
        table[P1N] = ev(("d2d4", score_for(52)), ("f1c4", score_for(45)))
        tree, _ = self.grow(table)
        self.assertNotIn(P1N, self.notes(tree))
        self.assertEqual(self.notes(tree)[E4E5], ["g1f3", "f1c4"])
        (nf3,) = tree.fill(board_at(["e2e4", "e7e5"], 2), [Choice("g1f3", GOOD, score_for(52))])
        self.assertEqual([c.move for c in nf3.children], ["b8c6", "g8f6"])  # still on the card, as a leaf

    def test_g3_nothing_reaches_the_target(self):
        table = run_table()
        table[Q1] = ev(("d2d4", score_for(52)), ("f1c4", score_for(45)))
        table[G1] = ev(("d2d3", score_for(52)), ("g1f3", score_for(45)))
        tree, _ = self.grow(table)
        self.assertEqual((tree.decisions, tree.only), ([], {}))

    def test_g7_g8_the_ply_limit_and_cuts_inside_the_run_prune(self):
        self.assertEqual(self.grow(run_table(), config=Config.from_dict({"tree_max_plies": 4}))[0].decisions, [])
        table = run_table()
        table[X1] = ev(("g8f6", drawn(52)), ("d7d6", score_for(56)))
        table[X2] = ev(("b8c6", drawn(52)), ("d7d6", score_for(56)))
        self.assertEqual(self.grow(table)[0].decisions, [])

    def test_a_position_that_failed_is_not_searched_again_with_as_many_plies_left_or_fewer(self):
        tree = Tree(FakeAnalyser(table=run_table()), Config())
        board = board_at(["e2e4", "e7e5", "g1f3", "b8c6"], 4)
        ctx, run = _Ctx(chess.WHITE, 2, 52.0, (52.0,)), follow._Run()
        with mock.patch.object(tree, "_status", wraps=tree._status) as status:
            self.assertFalse(tree._reach(board, ctx, "nowhere", 2, 5, run, None))
            searched = status.call_count
            self.assertFalse(tree._reach(board, ctx, "nowhere", 2, 5, run, None))
            self.assertFalse(tree._reach(board, ctx, "nowhere", 3, 5, run, None))
            self.assertEqual(status.call_count, searched)
            self.assertFalse(tree._reach(board, ctx, "nowhere", 1, 5, run, None))  # more plies left: again
            self.assertGreater(status.call_count, searched)
        self.assertEqual(board.fen(), board_at(["e2e4", "e7e5", "g1f3", "b8c6"], 4).fen())


class CardTest(TreeTest):
    def test_a1_every_move_ends_with_the_replies_within_one_percent(self):
        table = {
            E4: ev(("e7e5", score_for(52)), ("c7c5", score_for(52.6)), ("d7d6", score_for(53.5))),
            key("a2a3"): ev(("d7d5", score_for(45)), ("g8f6", score_for(45.4)), ("e7e5", score_for(46.5))),
        }
        tree = Tree(FakeAnalyser(table=table), Config())
        e4, a3 = tree.fill(chess.Board(), [Choice("e2e4", GOOD, score_for(52)), Choice("a2a3", 0, score_for(45))])
        self.assertEqual([c.move for c in e4.children], ["e7e5", "c7c5"])
        self.assertEqual([c.move for c in a3.children], ["d7d5", "g8f6"])  # a wrong move too
        self.assertEqual([c.children for c in a3.children], [[], []])  # one move and the reply, no more

    def test_a3_a4_a5_the_mistake_of_a_note(self):
        c = lambda *moves: [Choice(m, 0, score_for(50)) for m in moves]
        loss = {"bxf7": 0, "rad1": 11, "bh6": 15, "qh6": 0, "ng5": 2, "re1": 7, "bd3": 13}
        played = {"bh6": 2}
        self.assertEqual(pick_mistake(c("bxf7", "rad1", "bh6"), {"bxf7"}, loss, played).move, "bh6")
        self.assertEqual(pick_mistake(c("qh6", "ng5", "re1", "bd3"), {"qh6", "ng5"}, loss, {}).move, "re1")
        self.assertEqual(pick_mistake(c("bxf7", "rad1", "bh6"), {"bxf7"}, loss, {}).move, "rad1")
        self.assertIsNone(pick_mistake(c("bxf7"), {"bxf7"}, loss, {}))


class MateTest(TreeTest):
    def test_i1_mate_puzzles_keep_the_earlier_rules(self):
        table = {
            E4: ev(("e7e5", mate(3)), ("c7c5", mate(3)), ("d7d6", mate(2))),  # Black is mated in 3, 3 or 2
            E4E5: ev(("g1f3", mate(2)), ("b1c3", mate(2)), ("f1c4", mate(4))),  # a slower mate exists too: stop
            E4C5: ev(("g1f3", mate(2)), ("f1c4", score_for(70))),  # the next best is no mate: a note
        }
        tree, _ = self.grow(table, mate_puzzle=True)
        self.assertEqual(self.notes(tree), {E4C5: ["g1f3"]})


if __name__ == "__main__":
    unittest.main()
