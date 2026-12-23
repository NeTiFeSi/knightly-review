"""Statistics over annotated games."""

import io
import tempfile
import unittest
from pathlib import Path

import chess
import chess.pgn
from helpers import SICILIAN, game_from
from knightly import moveinfo, pgnfiles, ratings, stats, summary
from knightly.engine.search import Searcher
from knightly.tree import Annotator
from test_tree import BLUNDER, Engine, Maia, annotate


def game(pgn):
    return chess.pgn.read_game(io.StringIO(pgn))


def of(pgn, mine=chess.WHITE):
    s = stats.Stats()
    s.add(game(pgn), mine)
    return s.result()


class Sides(unittest.TestCase):
    PGN = "1. e4 { [%kr loss=0] } 1... e5 { [%kr loss=0] } 2. Nf3 $2 { [%kr loss=15] } 2... Nc6 { [%kr loss=1] } *"

    def test_split_by_side(self):
        r = of(self.PGN)
        self.assertEqual(r["you"]["all"]["errors"], [50, 1, 2])
        self.assertEqual(r["them"]["all"]["errors"], [0, 0, 2])
        self.assertEqual(of(self.PGN, chess.BLACK)["you"], r["them"])

    def test_by_piece_square_and_phase(self):
        you = of(self.PGN)["you"]
        self.assertEqual(you["piece:knight"]["errors"], [100, 1, 1])
        self.assertEqual(you["piece:pawn"]["errors"], [0, 0, 1])
        self.assertEqual(you["from:g1"], you["to:f3"])
        self.assertEqual(you["phase:opening"]["errors"], [50, 1, 2])

    def test_accuracy(self):
        self.assertEqual(of(self.PGN)["you"]["piece:pawn"]["accuracy"], [100, 1])


class Pieces(unittest.TestCase):
    def test_bishops_by_square_colour(self):
        board = chess.Board()
        self.assertEqual(stats.piece(board, chess.Move.from_uci("f1c4")), "bishop_light")
        self.assertEqual(stats.piece(board, chess.Move.from_uci("c1f4")), "bishop_dark")


class Choices(unittest.TestCase):
    def you(self, move, marks, good):
        return of("1. " + move + " " + marks + " { [%kr loss=1] [%best 0 0 " + good + "] } *")["you"]

    def test_a_good_move_with_it_when_others_had_one_too(self):
        you = self.you("Nf3", "$1", "g1f3,e2e4")
        self.assertEqual(you["piece:knight"]["chosen"], [100, 1, 1])
        self.assertEqual(you["piece:pawn"]["chosen"], [0, 0, 1])
        self.assertEqual(you["to:f3"]["chosen"], [100, 1, 1])
        self.assertEqual(you["to:e4"]["chosen"], [0, 0, 1])

    def test_no_choice_when_every_good_move_is_of_that_kind(self):
        you = self.you("e4", "$1", "e2e4,d2d4")
        self.assertNotIn("chosen", you["piece:pawn"])
        self.assertEqual(you["to:e4"]["chosen"], [100, 1, 1])

    def test_played_when_it_had_no_good_move(self):
        you = self.you("Nf3", "$2", "e2e4,d2d4")
        self.assertEqual(you["piece:knight"]["anyway"], [100, 1, 1])
        self.assertEqual(you["piece:knight"]["anyway_error"], [100, 1, 1])
        self.assertEqual(you["to:h3"]["anyway"], [0, 0, 1])
        self.assertNotIn("piece:queen", you)  # it could not move

    def test_played_without_error(self):
        you = self.you("Nf3", "", "e2e4,d2d4")
        self.assertEqual(you["piece:knight"]["anyway"], [100, 1, 1])
        self.assertEqual(you["piece:knight"]["anyway_error"], [0, 0, 1])

    def test_nothing_when_every_move_holds_or_nothing_is_recorded(self):
        for comment in ("[%kr loss=0] [%best 0 0 -]", "[%kr loss=0]"):
            r = of("1. e4 { " + comment + " } *")["you"]
            self.assertNotIn("piece:knight", r)


class Found(unittest.TestCase):
    def you(self, move):
        return of("1. " + move + " *")["you"]["all"]

    def test_single_and_brilliant(self):
        you = self.you("e4 $3 { [%kr loss=0 p=0.04] [%best 1 1 e2e4] }")
        self.assertEqual(you["only"], [100, 1, 1])
        self.assertEqual(you["brilliant"], [100, 1, 1])
        missed = self.you("a3 $2 { [%kr loss=15 p=0.2] [%best 1 0 e2e4] }")
        self.assertEqual(missed["only"], [0, 0, 1])
        self.assertNotIn("brilliant", missed)

    def test_creative_needs_the_unexpected_move(self):
        rare = self.you("e4 $1 { [%kr loss=0 p=0.04] [%best 0 1 e2e4,d2d4,g1f3] }")
        self.assertEqual(rare["creative"], [100, 1, 1])
        common = self.you("e4 $1 { [%kr loss=0 p=0.40] [%best 0 1 e2e4,d2d4,g1f3] }")
        self.assertEqual(common["creative"], [0, 0, 1])
        self.assertEqual(common["good"], [100, 1, 1])

    def test_errors_by_mark(self):
        you = self.you("e4 $4 { [%kr loss=30] }")
        self.assertEqual((you["blunder"], you["mistake"], you["errors"]), ([100, 1, 1], [0, 0, 1], [100, 1, 1]))


class Unexpected(unittest.TestCase):
    def errors(self, played, good, others=""):
        pgn = (
            f"1. a4 $4 {{ [%kr loss=30 p={played}] [%best 0 0 e2e4,d2d4] }} (1. e4 $1 {{ [%kr p={good}] }}) {others} *"
        )
        return of(pgn)["you"]["all"].get("unexpected")

    def test_an_error_no_likelier_than_a_good_move(self):
        self.assertEqual(self.errors(0.2, 0.3), [100, 1, 1])
        self.assertEqual(self.errors(0.2, 0.2), [100, 1, 1])
        self.assertEqual(self.errors(0.3, 0.2), [0, 0, 1])

    def test_only_the_good_moves_of_the_variations_count(self):
        self.assertEqual(self.errors(0.3, 0.2, "(1. Nf3 { [%kr p=0.9] })"), [0, 0, 1])
        self.assertEqual(self.errors(0.3, 0.2, "(1. d4 $1 { [%kr p=0.4] })"), [100, 1, 1])

    def test_as_the_comment_says(self):
        for picked, unexpected in (({"f3": 0.2, "e4": 0.6}, 1), ({"f3": 0.6, "e4": 0.2}, 0)):
            maia = Maia(lambda b, picked=picked: picked if b.fen() == chess.STARTING_FEN else {})
            pg = game("1. f3 *")
            Annotator(Searcher(Engine(BLUNDER, -400), 1), maia, {True: 1500, False: 1400}).annotate(pg, chess.WHITE)
            self.assertEqual("wouldn't expect" in pg.variations[0].comment, bool(unexpected))
            s = stats.Stats()
            s.add(pg, chess.WHITE)
            self.assertEqual(s.result()["you"]["all"]["unexpected"], [100 * unexpected, unexpected, 1])


class Like(unittest.TestCase):
    BOTH = summary.LIKE + " you like 1200–1800, opponent like 1400–2200."
    LICHESS, CHESSCOM = "https://lichess.org/abc", "https://www.chess.com/game/1"

    def game(self, text=BOTH, date="2026.11.30", site=LICHESS, tc="600+0", event="?"):
        head = f'[Event "{event}"]\n[Date "{date}"]\n[Site "{site}"]\n[TimeControl "{tc}"]\n'
        return game(head + f'[WhiteElo "1500"]\n[BlackElo "1400"]\n\n1. e4 e5 {{ {text} }} *')

    def result(self, *games):
        s = stats.Stats()
        for g in games:
            s.add(g, chess.WHITE)
        return s.result()

    def groups(self, *games):
        return list(self.result(*games)["ratings"])

    def test_of_each_side_overall_and_by_month(self):
        r = self.result(self.game("It ended. • " + self.BOTH + " • More."))["ratings"]["rapid"]
        you = {"like": [1500, 1, 300], "rating": [1500, 1]}
        self.assertEqual(r["you"], {"all": you, "2026.11": you})
        self.assertEqual(r["them"]["all"], {"like": [1800, 1, 400], "rating": [1400, 1]})
        self.assertEqual(list(self.result(self.game(date="????.??.??"))["ratings"]["rapid"]["you"]), ["all"])

    def test_the_narrower_range_counts_more(self):
        wide, narrow = summary.LIKE + " you like 1000–2000.", summary.LIKE + " you like 1900–2100."
        r = self.result(self.game(wide), self.game(narrow))["ratings"]["rapid"]
        like, games, margin = r["you"]["all"]["like"]
        self.assertGreater(like, 1950)
        self.assertEqual(games, 2)
        self.assertLess(margin, 100)

    def test_without_an_estimate_or_a_rating_there_is_none(self):
        self.assertEqual(self.groups(self.game("It ended.")), [])
        r = self.result(self.game(summary.LIKE + " opponent like 1400–2200."))["ratings"]["rapid"]
        self.assertEqual((r["you"], r["them"]["all"]["like"][1]), ({}, 1))

    def test_time_classes_apart_the_most_played_first(self):
        blitz, rapid = self.game(tc="180+2"), self.game(tc="600+5")
        r = self.result(blitz, rapid, rapid)["ratings"]
        self.assertEqual({g: r[g]["you"]["all"]["rating"][1] for g in r}, {"rapid": 2, "blitz": 1})
        self.assertEqual(list(r), ["rapid", "blitz"])

    def test_the_classes_of_each_site(self):
        for site, tc, event, group in (
            (self.LICHESS, "15+0", "?", "bullet"),
            (self.LICHESS, "300+5", "?", "rapid"),
            (self.CHESSCOM, "300+5", "?", "blitz"),
            (self.LICHESS, "1800+0", "?", "classical"),
            (self.CHESSCOM, "1800+0", "?", "rapid"),
            (self.CHESSCOM, "300+5", "Rated rapid game", "rapid"),  # as the site says
            (self.CHESSCOM, "", "Rated daily game", "daily"),
            (self.LICHESS, "-", "?", "correspondence"),
            (self.LICHESS, "", "Club night", "other"),
        ):
            self.assertEqual(self.groups(self.game(site=site, tc=tc, event=event)), [group], (site, tc, event))

    def test_a_game_of_no_site_does_not_choose_the_scale(self):
        r = self.result(self.game(site="?"), self.game(site="?"), self.game(site=self.CHESSCOM))
        self.assertEqual(r["scale"], ratings.CHESSCOM)
        self.assertEqual(self.result(self.game(site="?"))["scale"], ratings.LICHESS)

    def test_below_the_conversion_table(self):
        low = self.game(summary.LIKE + " you like 1000–1600.", tc="1800+0")
        low.headers["WhiteElo"] = "900"
        r = self.result(low, self.game(site=self.CHESSCOM), self.game(site=self.CHESSCOM))
        self.assertEqual(r["scale"], ratings.CHESSCOM)
        rapid = r["ratings"]["rapid"]["you"]["all"]
        self.assertGreater(rapid["rating"][0], 1000)  # of 1500, 1500 and that one
        self.assertGreater(rapid["like"][0], 600)

    def test_a_range_that_is_cut_off_does_not_count_more(self):
        usual, cut = (summary.LIKE + f" you like {r}." for r in ("1000–1600", "800–1000"))
        r = self.result(*[self.game(usual)] * 5, self.game(cut))["ratings"]["rapid"]["you"]["all"]
        self.assertEqual(r["like"][0], round((5 * 1300 + 900) / 6))
        r = self.result(self.game(usual), self.game(summary.LIKE + " you like 2400–2600."))["ratings"]["rapid"]
        self.assertEqual(r["you"]["all"]["like"][0], 1900)

    def test_moves_saved_after_the_last_one(self):
        pgn = str(self.game()).replace(" *", " 2. Nf3 Nc6 *")
        self.assertEqual(self.result(game(pgn))["ratings"], self.result(self.game())["ratings"])
        self.assertTrue(self.result(game(pgn))["ratings"])

    def test_on_the_scale_of_the_site_of_most_games(self):
        for tc, kind in (("600+0", "rapid"), ("300+5", "blitz"), ("60+0", "bullet")):
            r = self.result(self.game(site=self.CHESSCOM, tc=tc))
            self.assertEqual(r["scale"], ratings.CHESSCOM)
            you = r["ratings"][kind]["you"]["all"]
            self.assertEqual(you["rating"], [1500, 1])  # the one the player had
            ends = [ratings.near(e, ratings.LICHESS, ratings.CHESSCOM, kind) for e in (1200, 1800)]
            self.assertAlmostEqual(you["like"][0], sum(ends) / 2, delta=1)
        r = self.result(self.game(), self.game(), self.game(site=self.CHESSCOM))
        you = r["ratings"]["rapid"]["you"]["all"]
        self.assertEqual((r["scale"], you["like"][0]), (ratings.LICHESS, 1500))
        theirs = ratings.convert(1500, ratings.CHESSCOM, ratings.LICHESS, "rapid")
        self.assertEqual(you["rating"], [round((1500 + 1500 + theirs) / 3), 3])


class Clocks(unittest.TestCase):
    def test_time_per_move_fast_errors_and_time_trouble(self):
        pgn = (
            '[TimeControl "60+2"]\n\n1. e4 { [%kr loss=0] [%clk 0:00:50] } 1... e5 { [%kr loss=0] [%clk 0:00:40] } '
            "2. Nf3 { [%kr loss=0] [%clk 0:00:04] } 2... Nc6 { [%kr loss=0] [%clk 0:00:30] } "
            "3. Bc4 $2 { [%kr loss=15] [%clk 0:00:03] } *"
        )
        r = of(pgn)
        self.assertEqual(r["you"]["all"]["time"], [round((10 + 48 + 3) / 3, 1), 3])
        self.assertEqual(r["them"]["all"]["time"], [16.0, 2])
        self.assertEqual(r["you"]["all"]["time_bad"], [3.0, 1])
        self.assertEqual(r["you"]["all"]["fast_errors"], [100, 1, 1])
        self.assertEqual(r["you"]["all"]["trouble_errors"], [100, 1, 1])


class Games(unittest.TestCase):
    def test_conversion_and_resilience(self):
        pgn = '[Result "1/2-1/2"]\n\n1. e4 { [%eval 6.0] } 1... e5 { [%eval 0.0] } 1/2-1/2'
        r = of(pgn)
        self.assertEqual(r["you"]["all"]["conversion"], [0, 0, 1])
        self.assertEqual(r["them"]["all"]["resilience"], [100, 1, 1])


class Results(unittest.TestCase):
    def test_by_colour_and_opening(self):
        pgn = '[Result "1-0"]\n\n1. e4 c5 1-0'
        r = of(pgn)
        self.assertEqual(r["results"], {"white": [1, 0, 0], "black": [0, 0, 0]})
        self.assertEqual(r["openings"]["white"], {"Sicilian Defense": [1, 0, 0]})
        self.assertEqual(of(pgn, chess.BLACK)["openings"]["black"], {"Sicilian Defense": [0, 0, 1]})


class Recorded(unittest.TestCase):
    def test_the_annotator_records_the_best_move_on_the_games_moves_only(self):
        annotated = annotate("1. f3 *", BLUNDER)
        found = moveinfo.read_best(annotated.variations[0].comment)
        self.assertEqual(([m.uci() for m in found.good], found.only), (["e2e4", "d2d4"], False))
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
