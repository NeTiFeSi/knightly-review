"""Maia-3 for the Elo of a game (engine/maia.py), with a fake model: the search, the moves counted, the wheels picked,
and its use by the select stage's `elo` skip rule."""

from __future__ import annotations

import time
import unittest
from unittest import mock

import chess
from helpers import FakeAnalyser, game_from
from knightly import gamestats, supervisor
from knightly.config import Config
from knightly.engine import maia
from test_core import CFG, PUNISH_TABLE, recent, seed
from test_supervisor import context

SHUFFLE = ["g1f3", "g8f6", "f3g1", "f6g8"] * 12  # 48 plies, every position with a choice


class FakeMaia:
    """Every move is likeliest at `peak`: log p = -((elo - peak) / 300)² per move."""

    name = "fake"

    def __init__(self, peak: float = 1700):
        self.peak, self.calls = peak, 0

    def log_probs(self, positions, elos):
        self.calls += 1
        return [[-(((e - self.peak) / 300) ** 2) for e in elos] for _ in positions]

    def close(self):
        pass


class EncodingTest(unittest.TestCase):
    def test_moves_are_seen_from_the_side_to_move(self):
        board = chess.Board()
        self.assertEqual(maia.move_index(board, "e2e4"), maia.INDEX["e2e4"])
        board.push_uci("e2e4")
        self.assertEqual(maia.move_index(board, "e7e5"), maia.INDEX["e2e4"])  # Black's move, mirrored
        self.assertEqual(len(maia.MOVES), 64 * 64 + 8 * 8 * 4)
        self.assertEqual(maia.MOVES[-1], "h7h8n")

    def test_the_moves_counted(self):
        g = game_from(SHUFFLE, white=True, id="g")
        pos = maia.positions_of(g)
        self.assertEqual(len(pos), 16)  # White's moves from ply 16 on
        self.assertTrue(all(h[-1].turn == chess.WHITE and len(h) == maia.HISTORY for h, _ in pos))
        self.assertEqual(len(maia.positions_of(g, user=False)), 16)


class EstimateTest(unittest.TestCase):
    def test_the_peak_is_found(self):
        for peak in (650, 1700, 2500):
            f = FakeMaia(peak)
            got = maia.estimate_elo(game_from(SHUFFLE, white=True, id="g"), f)
            self.assertAlmostEqual(got, peak, delta=maia.TOLERANCE)
            self.assertLess(f.calls, 15)

    def test_too_few_moves_no_estimate(self):
        self.assertIsNone(maia.estimate_elo(game_from(SHUFFLE[:30], white=True, id="g"), FakeMaia()))

    def test_the_newest_wheel_for_this_python(self):
        project = {
            "releases": {
                "1.9.0": [{"filename": "x-1.9.0-cp313-cp313-win_amd64.whl"}],
                "2.0.0": [{"filename": "x-2.0.0-cp312-cp312-win_amd64.whl"}],
                "2.1.0rc1": [{"filename": "x-2.1.0rc1-cp313-cp313-win_amd64.whl"}],
                "1.10.0": [{"filename": "x-1.10.0-cp313-cp313-win_amd64.whl", "yanked": True}],
            }
        }
        got = maia.pick_wheel(project, "cp313", lambda n: n.endswith("win_amd64.whl"))
        self.assertEqual(got["filename"], "x-1.9.0-cp313-cp313-win_amd64.whl")
        self.assertIsNone(maia.pick_wheel(project, "cp311", lambda n: True))

    def test_the_method(self):
        self.assertEqual(maia.method(), "")
        self.assertEqual(maia.method(model="m.onnx"), "maia:onnx")
        self.assertEqual(maia.method(model="m.onnx", python="/usr/bin/python3"), "maia:python")


class SkipWithMaiaTest(unittest.TestCase):
    def sel(self, **kw):
        return Config.from_dict(kw).select

    def test_the_elo_comes_from_maia_when_given(self):
        g = game_from(SHUFFLE, white=True, id="g", result="0-1")
        sel = self.sel(skip_rules=["elo"], skip_elo_above=2000)
        self.assertTrue(gamestats.skips(g, {}, sel, lambda: 2100))
        self.assertFalse(gamestats.skips(g, {}, sel, lambda: 1900))
        self.assertFalse(gamestats.skips(g, {}, sel, lambda: None))  # unknown: the rule doesn't hold

    def test_maia_is_asked_only_when_it_matters(self):
        asked = []

        def elo():
            asked.append(1)
            return 2500

        won, lost = game_from(SHUFFLE, white=True, id="w", result="1-0"), game_from(SHUFFLE, white=True, id="l")
        lost.result = "0-1"
        self.assertTrue(gamestats.skips(won, {}, self.sel(skip_rules=["elo", "won"]), elo))  # "won" settles it
        self.assertFalse(gamestats.skips(lost, {}, self.sel(skip_rules=["elo", "won"], skip_logic="all"), elo))
        self.assertEqual(asked, [])


class SelectWithMaiaTest(unittest.TestCase):
    def config(self, **engine):
        d = {**CFG, "skip_rules": ["elo"], "skip_elo_above": 1500, **engine}
        return Config.from_dict(d)

    def run_select(self, cfg, opened):
        c = seed(self, [recent(end_ts=int(time.time()) - 3600)])
        sup = supervisor.Supervisor(context(c, cfg, lambda *a: FakeAnalyser(table=PUNISH_TABLE)))
        sup.run_stage("annotate")
        with (
            mock.patch.object(maia, "open_maia", side_effect=opened),
            mock.patch.object(maia, "MIN_MOVES", 1),
            mock.patch.object(maia, "FROM_PLY", 0),
        ):
            out = sup.run_stage("select")
        return c, out

    def test_a_game_maia_rates_high_gets_no_candidates(self):
        fake = FakeMaia(2000)
        c, out = self.run_select(self.config(maia_model="m.onnx"), lambda *a, **k: fake)
        self.assertEqual(c.candidates(), [])
        self.assertAlmostEqual(c.get(f"maia_elo:maia:onnx:{recent().key}")["elo"], 2000, delta=maia.TOLERANCE)
        self.assertEqual(out.warnings, [])

    def test_maia_rating_low_keeps_the_candidates(self):
        c, _ = self.run_select(self.config(maia_model="m.onnx"), lambda *a, **k: FakeMaia(1000))
        self.assertEqual(len(c.candidates()), 1)

    def test_a_broken_maia_falls_back_to_the_formula_and_says_so(self):
        def broken(*a, **k):
            raise RuntimeError("no onnxruntime")

        c, out = self.run_select(self.config(maia_model="m.onnx"), broken)
        self.assertEqual(len(c.candidates()), 1)  # the short game: too few moves for the formula, no skip
        self.assertIn("Maia-3 could not start", out.warnings[0])

    def test_no_maia_no_model_opened(self):
        def never(*a, **k):
            raise AssertionError("Maia opened without being set up")

        c, out = self.run_select(self.config(), never)
        self.assertEqual((len(c.candidates()), out.warnings), (1, []))

    def test_setting_maia_up_judges_the_candidates_again(self):
        old, new = self.config(), self.config(maia_model="m.onnx")
        self.assertNotEqual(supervisor._select_fingerprint(old), supervisor._select_fingerprint(new))
        sup = supervisor.Supervisor(context(seed(self, []), old, lambda *a: None))
        triggered = []
        sup.trigger = lambda name, manual=False: triggered.append(name)
        sup.reconfigure(new)
        self.assertIn("select", triggered)


if __name__ == "__main__":
    unittest.main()
