"""The tree rules, on a scripted engine and a scripted Maia: no Stockfish, no model."""

import contextlib
import io
import threading
import unittest
from unittest import mock

import chess
import chess.engine
import chess.pgn
from knightly import comments, explore, moveinfo, nags, pgnfiles
from knightly.engine.search import Searcher
from knightly.http import Cancelled
from knightly.tree import Annotator
from knightly.winpct import Eval


class Engine:
    """Every move is worth `default` centipawns for the side to move, unless `table` names it (by the SAN moves that
    lead to it, space separated)."""

    def __init__(self, table=None, default=0):
        self.table, self.default = table or {}, default

    def _score(self, board, move):
        b = board.root()
        path = []
        for m in [*board.move_stack, move]:
            path.append(b.san(m))
            b.push(m)
        v = self.table.get(" ".join(path), self.default)
        score = v if isinstance(v, chess.engine.Score) else chess.engine.Cp(v)
        return chess.engine.PovScore(score, board.turn)

    def analyse(self, board, limit, multipv, root_moves=None):
        moves = root_moves or list(board.legal_moves)
        scored = sorted(
            ((self._score(board, m), m) for m in moves),
            key=lambda x: (x[0].relative.score(mate_score=100000), x[1].uci()),
            reverse=True,
        )
        return [{"score": s, "pv": [m]} for s, m in scored[:multipv]]


class Maia:
    """`pick(board)` gives the moves with probability, the rest of the legal moves share what is left."""

    def __init__(self, pick=None):
        self.pick = pick or (lambda b: {})

    def policy(self, board, self_elo, oppo_elo):
        named = {board.parse_san(s): p for s, p in self.pick(board).items()}
        rest = [m for m in board.legal_moves if m not in named]
        left = max(0.0, 1 - sum(named.values()))
        out = [*named.items(), *((m, left / len(rest)) for m in rest)]
        return sorted(out, key=lambda x: (-x[1], x[0].uci()))


def top(n):
    """The first `n` legal moves (by UCI) share 90 % of the probability."""

    def pick(board):
        moves = sorted(board.legal_moves, key=lambda m: m.uci())[:n]
        return {board.san(m): 0.9 / n for m in moves}

    return pick


def known(board):
    """At the start e4 and d4 are common moves (no !!); elsewhere the first legal move is."""
    return {"e4": 0.45, "d4": 0.45} if board.fen() == chess.STARTING_FEN else top(1)(board)


def annotate(pgn, table, maia=None, default=-400):
    game = chess.pgn.read_game(io.StringIO(pgn))
    Annotator(Searcher(Engine(table, default), 1), maia or Maia(known), {True: 1500, False: 1400}).annotate(game)
    return game


def depth(node):
    return max((1 + depth(c) for c in node.variations), default=0)


# 1. f3 is scripted as a blunder; e4 and d4 are the only moves that hold
BLUNDER = {"e4": 30, "d4": 25, "f3": -300}


class Mainline(unittest.TestCase):
    def test_blunder_gets_every_good_move_as_a_variation(self):
        game = annotate("1. f3 *", BLUNDER)
        self.assertEqual([game.board().san(v.move) for v in game.variations], ["f3", "e4", "d4"])
        self.assertEqual(game.variations[0].nags, {nags.BLUNDER})
        self.assertTrue(all(v.nags == {nags.GOOD} for v in game.variations[1:]))

    def test_a_good_move_gets_no_variations(self):
        game = annotate("1. e4 *", BLUNDER)
        self.assertEqual(len(game.variations), 1)
        self.assertEqual(game.variations[0].nags, {nags.GOOD})

    def test_no_mark_when_every_move_holds(self):
        game = annotate("1. e4 *", {}, default=0)
        self.assertEqual(game.variations[0].nags, set())

    def test_every_move_has_an_eval(self):
        game = annotate("1. f3 *", BLUNDER)
        stack = list(game.variations)
        while stack:
            n = stack.pop()
            self.assertIn("[%eval", n.comment)
            stack += n.variations

    def test_comment(self):
        game = annotate("1. f3 *", BLUNDER)
        self.assertIn("Best was e4", game.variations[0].comment)

    def test_clock_is_kept(self):
        game = annotate("1. f3 { [%clk 0:02:59] } *", BLUNDER)
        self.assertEqual(game.variations[0].clock(), 179)


class Refined(unittest.TestCase):
    def test_only(self):
        game = annotate("1. e4 *", {"e4": 30}, Maia(lambda b: {"e4": 0.5} if b.fen() == chess.STARTING_FEN else {}))
        self.assertEqual(game.variations[0].nags, {nags.ONLY})

    def test_brilliant(self):
        maia = Maia(lambda b: {"a3": 0.95} if b.fen() == chess.STARTING_FEN else {})
        game = annotate("1. e4 *", {"e4": 30}, maia)
        self.assertEqual(game.variations[0].nags, {nags.BRILLIANT})

    def test_interesting(self):
        def pick(board):
            if board.fen() == chess.STARTING_FEN:
                return {"e4": 0.5}
            return {"f6": 0.7, "e5": 0.3} if len(board.move_stack) == 1 else {}

        game = annotate("1. e4 *", {"e4": 0, "d4": 0, "e4 e5": 0, "e4 f6": -500}, Maia(pick), default=-30)
        self.assertEqual(game.variations[0].nags, {nags.INTERESTING})


class Mates(unittest.TestCase):
    def test_delayed_mate(self):
        game = annotate("1. e4 *", {"d4": chess.engine.Mate(3), "e4": chess.engine.Mate(5)})
        main, alt = game.variations[:2]
        self.assertEqual(main.nags, {nags.DUBIOUS})
        self.assertEqual(main.comment.split(" [%eval")[0], "Mates in 5; d4 mates in 3.")
        self.assertEqual(game.board().san(alt.move), "d4")


class Lines(unittest.TestCase):
    def test_the_best_move_gets_the_likeliest_reply_and_nothing_more(self):
        def pick(board):
            return {"e5": 0.5, "c5": 0.35} if len(board.move_stack) == 1 else top(1)(board)

        game = annotate("1. f3 *", BLUNDER, Maia(pick))
        e4 = game.variations[1]
        self.assertEqual([e4.board().san(v.move) for v in e4.variations], ["e5"])
        self.assertIn("Played by 50% at 1400.", e4.variations[0].comment)
        self.assertEqual(depth(e4), 1)

    def test_the_other_good_moves_are_leaves(self):
        table = {m: 30 for m in ("e4", "d4", "c4", "Nf3", "g3", "b3")} | {"f3": -300}
        game = annotate("1. f3 *", table)
        alts = game.variations[1:]
        self.assertEqual(len(alts), 6)
        self.assertEqual(sorted(depth(alt) for alt in alts), [0, 0, 0, 0, 0, 1])

    def test_mate_on_the_board_ends_the_line(self):
        fen = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
        table = {"Ra8#": chess.engine.Mate(1), "Kf1": 0}
        game = annotate(f'[SetUp "1"]\n[FEN "{fen}"]\n\n1. Kf1 *', table, default=0)
        mate = game.variation(game.board().parse_san("Ra8#"))
        self.assertEqual(mate.variations, [])


class OnDemand(unittest.TestCase):
    def setUp(self):
        self.game = chess.pgn.read_game(io.StringIO("1. e4 *"))
        self.node = self.game.variations[0]
        self.tree = Annotator(Searcher(Engine({"e4 e5": 0}, -400), 1), Maia(top(2)), {True: 1500, False: 1500})

    def sans(self):
        return [self.node.board().san(v.move) for v in self.node.variations]

    def test_a_move(self):
        child = self.tree.add_move(self.node, chess.Move.from_uci("f7f6"))
        self.assertEqual(self.sans(), ["f6"])
        self.assertIn("[%eval", child.comment)
        self.assertIs(self.tree.add_move(self.node, chess.Move.from_uci("f7f6")), child)

    def test_best(self):
        self.tree.add_best(self.node)
        self.assertEqual(self.sans(), ["e5"])
        self.assertTrue(self.node.variations[0].nags)

    def test_replies(self):
        self.tree.add_replies(self.node)
        self.tree.add_replies(self.node)
        self.assertEqual(len(self.sans()), 2)
        self.assertIn("Played by 45%", self.node.variations[0].comment)


class OwnRatings(unittest.TestCase):
    def test_the_comments_give_them_as_they_are(self):
        ratings = {True: 1585, False: 1500}
        tree = Annotator(Searcher(Engine(), 1), Maia(top(2)), ratings, lambda r: r - 372, {True: 1212})
        self.assertEqual(tree.said, {True: 1212, False: 1128})


class Grow(unittest.TestCase):
    def tree(self):
        return Annotator(Searcher(Engine(), 1), Maia(top(2)), {True: 1500, False: 1500})

    def test_a_move_deep_in_the_tree(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 e5 (1... c5) *"))
        path = explore.grow(game, ["e2e4", "c7c5"], "move", "g1f3", self.tree())
        self.assertEqual(path, ["e2e4", "c7c5", "g1f3"])
        self.assertIn("2. Nf3", str(game))

    def test_a_position_is_filled_in_where_it_is(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 *"))
        self.assertEqual(explore.grow(game, ["e2e4"], "auto", "", self.tree()), ["e2e4"])
        self.assertGreaterEqual(len(game.variations[0].variations), 2)

    def test_the_end_of_the_game_is_noted_once_moves_follow_it(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 e5 *"))
        explore.grow(game, ["e2e4"], "move", "c7c5", self.tree())
        self.assertIn("[%end]", game.end().comment)
        explore.grow(game, ["e2e4", "e7e5"], "move", "g1f3", self.tree())
        explore.grow(game, ["e2e4", "e7e5", "g1f3"], "move", "b8c6", self.tree())
        again = chess.pgn.read_game(io.StringIO(str(game)))
        self.assertEqual(str(again).count("[%end]"), 1)
        self.assertEqual([n.san() for n in again.mainline()], ["e4", "e5", "Nf3", "Nc6"])
        self.assertEqual([n.san() for n in pgnfiles.played(again)], ["e4", "e5"])
        self.assertEqual([explore.in_game(n) for n in (again, *again.mainline())], [True, True, False, False, False])
        self.assertFalse(explore.in_game(again.variations[0].variations[1]))

    def test_the_end_is_still_known_without_the_summary(self):
        text = "1. e4 e5 { After the game: Win by resignation, 2 moves (1-0). } 2. Nf3 *"
        game = chess.pgn.read_game(io.StringIO(text))
        explore.set_comment(game, ["e2e4", "e7e5"], "mine")
        self.assertNotIn("After", str(game))
        self.assertEqual(len(pgnfiles.played(game)), 2)

    def test_castling_as_the_card_writes_it(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 *"))
        path = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5"]
        self.assertEqual(explore.grow(game, path, "move", "e1h1", self.tree())[-1], "e1h1")
        self.assertIn("O-O", str(game))
        explore.grow(game, [*path, "e1h1"], "auto", "", self.tree())

    def test_an_illegal_move(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 *"))
        with self.assertRaises(ValueError):
            explore.grow(game, [], "move", "e2e5", self.tree())


class MoveInfo(unittest.TestCase):
    def test_every_annotated_move_carries_its_numbers(self):
        game = annotate("1. f3 *", BLUNDER)
        e4 = moveinfo.read(game.variations[1].comment)
        self.assertEqual(e4["sf"], 1)
        self.assertEqual(e4["loss"], 0)
        self.assertEqual(e4["p"], 0.45)
        self.assertGreater(moveinfo.read(game.variations[0].comment)["loss"], 20)

    def test_words_change_and_commands_stay(self):
        out = moveinfo.with_text("Old. [%eval 0.3] [%kr sf=1]", "mine {x}")
        self.assertEqual(out, "mine (x) [%eval 0.3] [%kr sf=1]")


class Live(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()
        uci = chess.Move.from_uci
        self.evals = {uci("e2e4"): Eval(cp=40), uci("d2d4"): Eval(cp=35), uci("f2f3"): Eval(cp=-300)}
        self.judged = explore.judge(self.board, self.evals, [(uci("e2e4"), 0.6), (uci("f2f3"), 0.1)])

    def test_judge(self):
        self.assertEqual([j["nag"] for j in self.judged], [nags.GOOD, nags.GOOD, nags.BLUNDER])
        self.assertEqual(self.judged[0]["info"], {"sf": 1, "loss": 0, "maia": 1, "p": 0.6})

    def test_refresh_marks_a_variation(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 (1. f3 $1) *"))
        explore.refresh(game, self.evals, self.judged, mainline=True, depth=20, floor=12)
        self.assertEqual(game.variations[1].nags, {nags.BLUNDER})
        self.assertIn("[%eval -3.00,20]", game.variations[1].comment)

    def test_refresh_replaces_only_a_shallower_evaluation(self):
        for stored, floor, replaced in (("0.50,19", 12, True), ("0.50,20", 12, False), ("0.50", 25, False)):
            game = chess.pgn.read_game(io.StringIO("1. e4 (1. f3 { [%eval " + stored + "] }) *"))
            explore.refresh(game, self.evals, self.judged, mainline=True, depth=20, floor=floor)
            self.assertEqual("-3.00,20" in game.variations[1].comment, replaced, stored)

    def found(self, game, evals=None, depth=20, floor=12, node=None, held=None):
        """What a search to `depth` finds to hold, as `Held.settled` gives it."""
        held = held or explore.Held(game, floor)
        evals = evals or self.evals
        judged = explore.judge(self.board, evals, [])
        explore.refresh(node or game, evals, judged, mainline=True, depth=depth, floor=floor, held=held)
        return held.settled()

    def test_refresh_neither_makes_nor_unmakes_a_mistake_of_the_game(self):
        game = chess.pgn.read_game(io.StringIO("1. f3 $1 *"))
        self.assertEqual(self.found(game), {})
        self.assertEqual(game.variations[0].nags, {nags.GOOD})
        game = chess.pgn.read_game(io.StringIO("1. e4 $4 *"))
        self.assertEqual(self.found(game), {1: (20, nags.GOOD)})
        self.assertEqual(game.variations[0].nags, {nags.BLUNDER})

    def test_a_mistake_holds_by_a_clearly_deeper_search_only(self):
        for depth, floor, settled in (
            (13, 12, False),
            (15, 12, False),
            (16, 12, True),
            (21, 20, False),
            (24, 20, True),
        ):
            game = chess.pgn.read_game(io.StringIO("1. e4 $4 *"))
            self.assertEqual(bool(self.found(game, depth=depth, floor=floor)), settled, (depth, floor))

    def test_a_forced_mate_is_searched_no_deeper(self):
        uci = chess.Move.from_uci
        evals = {uci("e2e4"): Eval(mate=3), uci("d2d4"): Eval(cp=0)}
        game = chess.pgn.read_game(io.StringIO("1. e4 $6 *"))
        self.assertTrue(self.found(game, evals, depth=16, floor=14))

    def test_a_deeper_search_takes_back_that_a_mistake_holds(self):
        uci = chess.Move.from_uci
        worse = {uci("d2d4"): Eval(cp=300), uci("e2e4"): Eval(cp=0)}
        unlisted = {uci("d2d4"): Eval(cp=300), uci("c2c4"): Eval(cp=290)}
        for later in (worse, unlisted):
            game = chess.pgn.read_game(io.StringIO("1. e4 $4 *"))
            held = explore.Held(game, 12)
            self.assertTrue(self.found(game, held=held))
            self.assertEqual(self.found(game, later, depth=21, held=held), {})

    def test_clearing_a_mistake(self):
        said = (
            "Loses 30% (50% → 20%). Best was d4 (50%). This blunder is expected from a player rated 1500 (Maia-3: 12% "
            "for it, <1% for d4). Finding a good move here is only expected from about 1900. I saw a ghost."
        )
        saved = chess.pgn.read_game(io.StringIO("1. e4 $4 $14 { " + said + " [%best 1 0 d2d4] } *")).variations[0]
        game = chess.pgn.read_game(io.StringIO("1. e4 $4 { Not saved. } *"))
        self.found(game)
        explore.clear(saved, game.variations[0], 20, nags.GOOD)
        self.assertEqual(saved.nags, {nags.GOOD, 14})
        words = moveinfo.words(saved.comment)
        self.assertEqual(words, "A deeper search (depth 20) finds that this move holds. I saw a ghost.")
        self.assertEqual(saved.eval_depth(), 20)
        self.assertIn("loss", moveinfo.read(saved.comment))
        best = moveinfo.read_best(saved.comment)
        self.assertEqual(([m.uci() for m in best.good], best.only), (["d2d4", "e2e4"], False))
        self.assertTrue(moveinfo.is_held(saved.comment))

    def test_the_good_moves_once_a_mistake_holds(self):
        e4 = chess.Move.from_uci("e2e4")
        for nag, p, after in (
            (nags.GOOD, 0.05, "[%best 0 2 d2d4,e2e4]"),
            (nags.ONLY, 0.5, "[%best 1 0 e2e4]"),
            (nags.BRILLIANT, 0.05, "[%best 1 1 e2e4]"),
            (0, 0.5, "[%best 0 0 -]"),
        ):
            self.assertEqual(moveinfo.now_holds("[%best 1 1 d2d4]", e4, nag, p), after)
        self.assertEqual(moveinfo.now_holds("Mine.", e4, nags.GOOD, 0.5), "Mine.")

    def test_a_mark_of_the_players_neither_hides_a_mistake_nor_goes(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 $4 $18 (1. d4 $14) *"))
        self.assertTrue(self.found(game))
        self.assertEqual(game.variations[0].nags, {nags.BLUNDER, 18})
        self.assertIn(14, game.variations[1].nags)

    def test_what_is_said_of_a_mistake_is_told_from_the_players_words(self):
        board = chess.Board()
        pos = mock.Mock(best=Eval(cp=40), best_move=chess.Move.from_uci("e2e4"))
        for after, nag, now in ((Eval(cp=-300), nags.BLUNDER, 25), (Eval(mate=-2), nags.BLUNDER, 0)):
            text = comments.of_move(board, pos, after, nag, probability=0, trap=0, rating=1500, opponent_rating=1500)
            self.assertEqual(text, f"Loses {54 - now}% (54% → {now}%). Best was e4.")
            for said in (text, text.replace("e4.", "e4 (54%).")):  # as 0.4 wrote it
                self.assertEqual(comments.without_error(f"{said} Mine."), "Mine.", said)
        pos = mock.Mock(best=Eval(mate=3), best_move=chess.Move.from_uci("e2e4"))
        for after in (Eval(cp=100), Eval(mate=5)):
            text = comments.of_move(board, pos, after, nags.MISTAKE, probability=0, trap=0, rating=1, opponent_rating=1)
            self.assertEqual(comments.without_error(text), "", text)
        for expected, found in ((False, None), (True, None), (True, 1900)):
            text = comments.of_error(nags.DUBIOUS, 1500, 0.005, "Nf3", 0.4, expected, found)
            self.assertEqual(comments.without_error(f"Mine. {text}"), "Mine.", text)

    def test_a_repetition_clears_nothing(self):
        game = chess.pgn.read_game(io.StringIO("1. Nf3 Nf6 2. Ng1 Ng8 3. e4 $4 *"))
        node = game.variations[0].variations[0].variations[0].variations[0]
        self.assertEqual(self.found(game, node=node), {})
        self.assertEqual(node.variations[0].nags, {nags.BLUNDER})

    def test_a_cleared_mistake_keeps_the_game_summary(self):
        game = chess.pgn.read_game(
            io.StringIO("1. e4 $2 { Loses 12% (50% → 38%). Best was d4 (50%). After the game: 3 losses • a draw } *")
        )
        explore.clear(game.variations[0], game.variations[0], 20, nags.GOOD)
        self.assertTrue(moveinfo.words(game.variations[0].comment).endswith("holds. After the game: 3 losses • a draw"))

    def test_refresh_keeps_a_mistake_of_the_game_that_does_not_hold(self):
        uci = chess.Move.from_uci
        evals = {uci("e2e4"): Eval(cp=40), uci("d2d4"): Eval(cp=0)}  # d4 loses 3.7: no mistake, and no ! either
        game = chess.pgn.read_game(io.StringIO("1. d4 $6 *"))
        self.assertEqual(self.found(game, evals), {})
        self.assertEqual(game.variations[0].nags, {nags.DUBIOUS})

    def test_a_variation_or_a_shallower_search_clears_nothing(self):
        game = chess.pgn.read_game(io.StringIO("1. d4 (1. e4 $4) *"))
        self.assertEqual(self.found(game), {})
        self.assertEqual(game.variations[1].nags, {nags.GOOD})
        game = chess.pgn.read_game(io.StringIO("1. e4 $4 { [%eval -3.00,22] } *"))
        self.assertEqual(self.found(game), {})
        self.assertEqual(game.variations[0].nags, {nags.BLUNDER})
        game = chess.pgn.read_game(io.StringIO("1. e4 $4 *"))  # unscored: as deep as the annotation
        self.assertEqual(self.found(game, depth=12), {})
        self.assertEqual(game.variations[0].nags, {nags.BLUNDER})


class Deepening(unittest.TestCase):
    def test_shallowest_first(self):
        d = explore.Depths()
        d.note("a", 20, False)
        d.note("b", 12, False)
        d.note("c", 30, False)
        d.note("d", 18, True)
        self.assertEqual(d.open(["a", "b", "c", "d", "e"]), ["e", "b", "a"])

    def test_in_steps_up_to_the_cap(self):
        d = explore.Depths()
        self.assertEqual(d.target("a"), 16)
        d.note("a", 20, False)
        self.assertEqual(d.target("a"), 24)
        d.note("a", 28, False)
        self.assertEqual(d.target("a"), 30)

    def test_a_shallower_search_takes_nothing_back(self):
        d = explore.Depths()
        d.note("a", 30, False)
        d.note("a", 12, False)
        self.assertTrue(d.settled("a"))

    def test_a_mate_seen_shallowly_is_not_settled(self):
        d = explore.Depths()
        d.note("a", 12, True)
        self.assertFalse(d.settled("a"))

    def test_the_positions_of_a_game(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 { [%eval 0.3,20] } (1. d4 { [%eval 0.2] }) e5 *"))
        found = explore.positions(game, floor=12)
        self.assertEqual([(b.fullmove_number, b.turn, d) for b, d, _ in found[:2]], [(1, True, 12), (1, False, 0)])
        self.assertEqual(len(found), 4)


class Replies(unittest.TestCase):
    def test_maias_moves_with_stockfishs_verdicts(self):
        board = chess.Board()
        uci = chess.Move.from_uci
        evals = {
            uci("e2e4"): Eval(cp=30),
            uci("d2d4"): Eval(cp=25),
            uci("g1f3"): Eval(cp=20),
            uci("f2f3"): Eval(cp=-300),
        }
        policy = [(uci("f2f3"), 0.5), (uci("d2d4"), 0.35), (uci("e2e4"), 0.1), (uci("g1f3"), 0.05)]
        found = {r["uci"]: r for r in explore.replies(board, evals, policy)}
        self.assertEqual(set(found), {"f2f3", "d2d4"})
        self.assertEqual(found["f2f3"]["nag"], nags.BLUNDER)
        self.assertEqual(found["f2f3"]["info"]["maia"], 1)
        self.assertNotIn("sf", found["f2f3"]["info"])  # not every move was searched


class Threats(unittest.TestCase):
    def found(self, now, evals, policy=(), free=None, third=None):
        first = [Eval(cp=0)] * 2 + [third or free] + [free] * 2 if free else []
        board = chess.Board()
        moves = [(chess.Move.from_uci(m), p) for m, p in policy]
        evals = {chess.Move.from_uci(m): e for m, e in evals.items()}
        return {t["uci"]: (t["expected"], t["info"]["gain"]) for t in explore.threats(board, now, first, evals, moves)}

    def test_only_what_wins_something_and_is_good_or_expected(self):
        evals = {"e2e4": Eval(cp=200), "d2d4": Eval(cp=100), "g1f3": Eval(cp=90), "a2a3": Eval(cp=30)}
        policy = [("d2d4", 0.6), ("a2a3", 0.3)]
        self.assertEqual(self.found(Eval(cp=0), evals, policy), {"e2e4": (False, 17.6), "d2d4": (True, 9.1)})
        self.assertEqual(self.found(Eval(cp=180), evals, policy), {})

    def test_what_any_free_move_wins_is_no_threat(self):
        evals = {"e2e4": Eval(cp=150), "d2d4": Eval(cp=70)}
        policy = [("d2d4", 0.9)]
        self.assertEqual(list(self.found(Eval(cp=0), evals, policy)), ["e2e4", "d2d4"])
        self.assertEqual(list(self.found(Eval(cp=0), evals, policy, free=Eval(cp=50))), ["e2e4"])
        evals = {"e2e4": Eval(cp=410), "d2d4": Eval(cp=400)}  # when all of them win a lot they are threats
        self.assertEqual(list(self.found(Eval(cp=0), evals, free=Eval(cp=400))), ["e2e4", "d2d4"])

    def test_what_only_parries_a_tactic_is_no_threat(self):
        lost, level = Eval(cp=-900), Eval(cp=0)  # the other side is about to win a queen, and any move saves it
        self.assertEqual(self.found(lost, {"e2e4": Eval(cp=20), "d2d4": level}, free=Eval(cp=-20)), {})
        evals = {"e2e4": Eval(cp=500), "d2d4": level}  # and this one wins something as well
        self.assertEqual(list(self.found(lost, evals, free=Eval(cp=-20))), ["e2e4"])
        self.assertEqual(list(self.found(lost, evals, free=Eval(cp=-880))), ["e2e4"])
        evals = {"e2e4": level, "d2d4": Eval(cp=-880)}  # one that wins the queen back when others don't
        self.assertEqual(list(self.found(lost, evals, free=Eval(cp=-880))), ["e2e4"])

    def test_a_queen_is_a_threat_in_a_decided_game_too(self):
        for scale in (1, 2):  # the phone's Stockfish gives about twice the desktop's
            lost, free = Eval(cp=-1450 * scale), Eval(cp=-1400 * scale)
            for after, threat in ((-900, True), (-1200, False)):
                evals = {"e2e4": Eval(cp=after * scale), "d2d4": free}
                self.assertEqual(bool(self.found(lost, evals, free=free)), threat, (scale, after))
        # three moves that do as much: that is what a free move is worth
        evals = {"e2e4": Eval(cp=-900), "d2d4": Eval(cp=-1400)}
        self.assertEqual(self.found(Eval(cp=-1450), evals, free=Eval(cp=-1400), third=Eval(cp=-950)), {})
        self.assertEqual(self.found(Eval(cp=300), {"e2e4": Eval(cp=350), "d2d4": Eval(cp=300)}, free=Eval(cp=300)), {})

    def test_a_mate_is_a_threat_in_a_won_position_too(self):
        evals = {"e2e4": Eval(mate=2, winner=True), "d2d4": Eval(cp=950)}
        self.assertEqual(list(self.found(Eval(cp=990), evals)), ["e2e4"])
        self.assertEqual(self.found(Eval(mate=3, winner=True), evals), {})  # a move ahead, but the same mate
        self.assertEqual(list(self.found(Eval(mate=4, winner=True), evals)), ["e2e4"])

    def test_the_position_after_a_pass(self):
        board = chess.Board()
        for san in ("e4", "a6", "e5", "d5"):
            board.push_san(san)
        other = explore.passed(board)
        self.assertEqual((other.turn, other.ep_square), (chess.BLACK, None))
        board.push_san("Bb5+")
        self.assertIsNone(explore.passed(board))
        self.assertEqual(board.turn, chess.BLACK)

    def test_evaluations_from_two_searches_are_ordered(self):
        evals = [
            Eval(mate=-1, winner=False),
            Eval(cp=50),
            Eval(mate=3, winner=True),
            Eval(mate=1, winner=True),
            Eval(cp=1500),
        ]
        best = sorted(evals, key=lambda e: explore.rank(e, chess.WHITE), reverse=True)
        self.assertEqual([e.mate or e.cp for e in best], [1, 3, 1500, 50, -1])


class LiveLines(unittest.TestCase):
    """The live search widens until its last line loses 5 or more."""

    def run_search(self, scores, depths=range(1, 15)):
        board = chess.Board()
        moves = list(board.legal_moves)[: len(scores)]
        asked = []

        @contextlib.contextmanager
        def search(n):
            asked.append(n)
            yield (
                {
                    "depth": d,
                    "multipv": i + 1,
                    "pv": [moves[i]],
                    "score": chess.engine.PovScore(
                        chess.engine.Cp(scores[i]) if isinstance(scores[i], int) else scores[i], chess.WHITE
                    ),
                }
                for d in depths
                for i in range(n)
            )

        return asked, list(explore.live_lines(board, search))

    def test_stops_at_the_first_line_that_loses_enough(self):
        asked, out = self.run_search([50, 45, 40, -200, -300])
        self.assertEqual(asked, [2, 3, 4])
        self.assertEqual(len(out[-1][1]), 4)

    def test_two_lines_when_the_second_already_loses(self):
        asked, _ = self.run_search([50, -300])
        self.assertEqual(asked, [2])

    def test_from_a_mate_until_a_line_is_no_mate(self):
        mate = chess.engine.Mate
        # +950 is within 5 of a mate's 100 %: it must stop the search all the same
        asked, _ = self.run_search([mate(2), mate(3), mate(7), 950, 900])
        self.assertEqual(asked, [2, 3, 4])

    def test_from_a_mate_until_a_line_is_mated(self):
        mate = chess.engine.Mate
        asked, _ = self.run_search([mate(2), mate(5), mate(-3), mate(-2)])
        self.assertEqual(asked, [2, 3])

    def test_when_being_mated_every_mated_line_is_taken(self):
        mate = chess.engine.Mate
        asked, _ = self.run_search([mate(-6), mate(-4), mate(-2), mate(3)])
        self.assertEqual(asked, [2, 3, 4])

    def test_reports_deepen(self):
        _, out = self.run_search([50, -300])
        self.assertEqual([d for d, _ in out], sorted(d for d, _ in out))


class Explain(unittest.TestCase):
    def comment(self, pick, rating=1500, pgn="1. f3 *", mine=chess.WHITE):
        class Rated(Maia):
            def policy(self, board, self_elo, oppo_elo):
                self.pick = lambda b: pick(self_elo) if b.fen() == chess.STARTING_FEN else {}
                return super().policy(board, self_elo, oppo_elo)

        game = chess.pgn.read_game(io.StringIO(pgn))
        ratings = {True: rating, False: 1400}
        Annotator(Searcher(Engine(BLUNDER, -400), 1), Rated(), ratings).annotate(game, mine=mine)
        return moveinfo.words(game.variations[0].comment)

    def test_expected_until_a_higher_rating(self):
        out = self.comment(lambda r: {"f3": 0.4, "e4": 0.2} if r < 1900 else {"f3": 0.1, "e4": 0.6})
        self.assertIn("blunder is expected from a player rated 1500 (Maia-3: 40% for it, 20% for e4).", out)
        self.assertIn("only expected from about 1900.", out)

    def test_on_the_scale_of_the_game(self):
        def policy(board, rating, _):
            names = {"f3": 0.4, "e4": 0.2} if rating < 1900 else {"f3": 0.1, "e4": 0.6}
            return Maia(lambda b: names if b.fen() == chess.STARTING_FEN else {}).policy(board, rating, _)

        game = chess.pgn.read_game(io.StringIO("1. f3 *"))
        searcher = Searcher(Engine(BLUNDER, -400), 1)
        maia = mock.Mock(policy=policy, outcome=None)
        Annotator(searcher, maia, {True: 1500, False: 1400}, lambda r: r - 480).annotate(game, mine=chess.WHITE)
        out = moveinfo.words(game.variations[0].comment)
        self.assertIn("expected from a player rated 1020 ", out)
        self.assertIn("only expected from about 1400.", out)
        self.assertEqual(moveinfo.read(game.variations[0].comment)["gap"], 400)

    def test_expected_at_every_rating(self):
        out = self.comment(lambda r: {"f3": 0.4, "e4": 0.2})
        self.assertIn("only expected from a chess engine.", out)

    def test_unexpected(self):
        out = self.comment(lambda r: {"f3": 0.05, "d4": 0.6})
        self.assertIn("blunder you wouldn't expect from a player rated 1500 (Maia-3: 5% for it, 60% for d4).", out)
        self.assertIn("What was your reasoning?", out)

    def test_the_opponents_mistakes_are_not_asked_about(self):
        out = self.comment(lambda r: {"f3": 0.05, "d4": 0.6}, mine=chess.BLACK)
        self.assertNotIn("reasoning", out)

    def test_a_move_played_in_review(self):
        game = chess.pgn.read_game(io.StringIO("1. e4 *"))
        table = {"e4": 30, "d4": 25, "a3": 0, "f3": -300}
        tree = Annotator(Searcher(Engine(table, -400), 1), Maia(), {True: 1500, False: 1500})
        explore.grow(game, [], "move", "a2a3", tree)
        said = moveinfo.words(game.variations[1].comment)
        self.assertIn("Not a bad move, but better moves were available (best: e4).", said)
        explore.grow(game, [], "move", "a2a3", tree)
        self.assertEqual(moveinfo.words(game.variations[1].comment), said)

    def test_several_moves_explained_in_place(self):
        game = chess.pgn.read_game(io.StringIO("1. f3 *"))
        tree = Annotator(Searcher(Engine(BLUNDER, -400), 1), Maia(), {True: 1500, False: 1500})
        self.assertEqual(explore.grow(game, [], "explain", "f2f3 h2h4", tree), [])
        self.assertTrue(all(moveinfo.read(v.comment).get("why") for v in game.variations))


class Pause(unittest.TestCase):
    def test_no_search_until_resumed(self):
        resume = threading.Event()
        searcher = Searcher(Engine(), 1, resume=resume)
        thread = threading.Thread(target=searcher.position, args=(chess.Board(),))
        thread.start()
        thread.join(0.5)
        self.assertTrue(thread.is_alive())
        resume.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())

    def test_cancelling_ends_the_wait(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Cancelled):
            Searcher(Engine(), 1, cancel, threading.Event()).position(chess.Board())


class Parallel(unittest.TestCase):
    def test_the_same_tree_with_several_engines(self):
        def run(n):
            game = chess.pgn.read_game(io.StringIO("1. f3 *"))
            searchers = [Searcher(Engine(BLUNDER, -400), 1) for _ in range(n)]
            Annotator(searchers, Maia(known), {True: 1500, False: 1400}).annotate(game)
            return str(game)

        self.assertEqual(run(1), run(4))


class Cancelling(unittest.TestCase):
    def test_stops(self):
        ev = threading.Event()
        ev.set()
        with self.assertRaises(Cancelled):
            Searcher(Engine(), 1, ev).position(chess.Board())


if __name__ == "__main__":
    unittest.main()
