"""The tree rules, on a scripted engine and a scripted Maia: no Stockfish, no model."""

import io
import threading
import unittest

import chess
import chess.engine
import chess.pgn
from knightly import nags
from knightly.engine.search import Searcher
from knightly.http import Cancelled
from knightly.tree import Annotator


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
    def test_replies_add_up_to_eighty_percent(self):
        def pick(board):
            return {"e5": 0.5, "c5": 0.35, "e6": 0.1} if len(board.move_stack) == 1 else top(1)(board)

        game = annotate("1. f3 *", {"e4": 30, "f3": -300}, Maia(pick), default=-400)
        e4 = game.variations[1]
        likely = [v for v in e4.variations if "Played by" in v.comment]
        self.assertEqual([e4.board().san(v.move) for v in likely], ["e5", "c5"])
        self.assertIn("Played by 50% at 1400.", likely[0].comment)

    def test_a_bad_reply_gets_the_good_replies_too(self):
        def pick(board):
            return {"f6": 0.9} if len(board.move_stack) == 1 else top(1)(board)

        game = annotate("1. f3 *", {"e4": 30, "f3": -300, "e4 e5": 0, "e4 f6": -600}, Maia(pick))
        e4 = game.variations[1]
        self.assertEqual({e4.board().san(v.move) for v in e4.variations}, {"f6", "e5"})

    def test_the_cap(self):
        # evaluations that swing by ply keep the line unstable
        class Swing(Engine):
            def _score(self, board, move):
                if not board.move_stack:
                    return super()._score(board, move)
                best = min(board.legal_moves, key=lambda m: m.uci())
                base = 100 if len(board.move_stack) % 4 < 2 else 300
                return chess.engine.PovScore(chess.engine.Cp(base if move == best else base - 500), board.turn)

        def best(board):
            m = min(board.legal_moves, key=lambda m: m.uci())
            return {board.san(m): 0.9}

        game = chess.pgn.read_game(io.StringIO("1. f3 *"))
        Annotator(Searcher(Swing({"e4": 30, "f3": -300}, -400), 1), Maia(best), {True: 1500, False: 1500}).annotate(
            game
        )
        self.assertLessEqual(depth(game.variations[1]) + 1, 8)

    def test_a_stable_line_ends_after_two_quiet_moves_each(self):
        def quiet(board):
            moves = sorted(
                (m for m in board.legal_moves if not board.is_capture(m) and not board.gives_check(m)),
                key=lambda m: m.uci(),
            )
            return {board.san(moves[0]): 0.9}

        class Flat(Engine):
            def _score(self, board, move):
                if not board.move_stack:
                    return super()._score(board, move)
                best = quiet(board)
                v = 30 if board.san(move) in best else -500
                sign = 1 if board.turn == chess.WHITE else -1
                return chess.engine.PovScore(chess.engine.Cp(v if v < 0 else 30 * sign), board.turn)

        game = chess.pgn.read_game(io.StringIO("1. f3 *"))
        Annotator(Searcher(Flat({"e4": 30, "f3": -300}, -400), 1), Maia(quiet), {True: 1500, False: 1500}).annotate(
            game
        )
        self.assertEqual(depth(game.variations[1]) + 1, 4)

    def test_more_than_five_alternatives_get_replies_and_stop(self):
        table = {m: 30 for m in ("e4", "d4", "c4", "Nf3", "g3", "b3")} | {"f3": -300}
        game = annotate("1. f3 *", table)
        alts = game.variations[1:]
        self.assertEqual(len(alts), 6)
        for alt in alts:
            self.assertEqual(depth(alt), 1)

    def test_more_than_five_replies_stop_the_line(self):
        def pick(board):
            return top(8)(board) if len(board.move_stack) == 1 else top(1)(board)

        game = annotate("1. f3 *", {"e4": 30, "f3": -300}, Maia(pick), default=-400)
        e4 = game.variations[1]
        likely = [v for v in e4.variations if "Played by" in v.comment]
        self.assertGreater(len(likely), 5)
        self.assertTrue(all(not v.variations for v in likely))

    def test_mate_on_the_board_ends_the_line(self):
        fen = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
        table = {"Ra8#": chess.engine.Mate(1), "Kf1": 0}
        game = annotate(f'[SetUp "1"]\n[FEN "{fen}"]\n\n1. Kf1 *', table, default=0)
        mate = game.variation(game.board().parse_san("Ra8#"))
        self.assertEqual(mate.variations, [])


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
