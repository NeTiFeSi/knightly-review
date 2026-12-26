"""What a card asks for during a review, with stand-ins for the engines and Anki."""

from __future__ import annotations

import concurrent.futures
import json
import pathlib
import sys
import unittest
from unittest import mock

ADDON = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADDON))
HAVE_BUILD = (ADDON / "knightly_review" / "vendor" / "knightly").is_dir()
try:
    import aqt  # noqa: F401

    HAVE_AQT = True
except ImportError:
    HAVE_AQT = False


@unittest.skipUnless(HAVE_BUILD and HAVE_AQT, "needs build.py --dev and aqt")
class ExpandTest(unittest.TestCase):
    def setUp(self):
        from knightly_review import expand

        self.expand = expand

    def test_the_card_is_told_whose_arrows_were_shown_last(self):
        mw = mock.Mock(**{"reviewer.state": "question", "pm.profile": {}})
        with mock.patch.object(self.expand, "mw", mw), mock.patch.object(self.expand, "_ours", return_value=True):
            self.assertNotIn("KnightlyArrows", self.expand._on_card_html("", None, "reviewAnswer"))
            for shown in ("maia", ""):
                self.expand._handle({"op": "arrows", "shown": shown})
                html = self.expand._on_card_html("", None, "reviewAnswer")
                self.assertIn(f'window.KnightlyArrows = "{shown}";', html)

    def test_the_card_is_told_the_effects_chosen_last(self):
        mw = mock.Mock(**{"reviewer.state": "question", "pm.profile": {}})
        with mock.patch.object(self.expand, "mw", mw), mock.patch.object(self.expand, "_ours", return_value=True):
            self.assertNotIn("KnightlyEffects", self.expand._on_card_html("", None, "reviewQuestion"))
            self.expand._handle({"op": "effects", "chosen": "sound=0 volume=50</script>"})
            html = self.expand._on_card_html("", None, "reviewQuestion")
            self.assertIn('window.KnightlyEffects = "sound=0 volume=50\\u003c/script>";', html)

    def test_the_space_bar_is_the_focused_controls(self):
        answer, other = mock.Mock(), mock.Mock()
        shortcuts = [(" ", answer), ("e", other)]
        self.expand._on_shortcuts("review", shortcuts)
        mw = mock.Mock()
        with mock.patch.object(self.expand, "mw", mw), mock.patch.object(self.expand, "_ours", return_value=True):
            self.expand._handle({"op": "keys", "here": True})
            shortcuts[0][1]()
            answer.assert_not_called()
            mw.reviewer.web.eval.assert_called_once()
            self.expand._forget_keys(None)  # another card, or its other side
            shortcuts[0][1]()
            answer.assert_called_once()
        self.assertIs(shortcuts[1][1], other)

    def test_the_front_is_told_who_finds_a_move(self):
        from knightly_review.vendor import chess

        def policy(board, rating, _theirs):
            found = "g1f3" if rating >= 2000 else "a2a3"
            return [(chess.Move.from_uci(found), 0.9)]

        def answer(shown, model="m", policy=policy):
            """`shown`: the card on screen when the answer comes."""
            note = {"Key": "lichess-abc", "PGN": '[WhiteElo "1500"]<br>[BlackElo "1500"]<br><br>1. e4 e5 2. Qh5 *'}
            card = mock.Mock(id=1)
            card.note.return_value = note
            mw = mock.Mock(**{"reviewer.state": "question", "reviewer.card": card})

            def run(work, done, uses_collection):
                future = concurrent.futures.Future()
                try:
                    future.set_result(work())
                except RuntimeError as e:
                    future.set_exception(e)
                mw.reviewer.card = mock.Mock(id=shown)
                done(future)

            mw.taskman.run_in_background = run
            maia = mock.Mock(policy=policy)
            with (
                mock.patch.object(self.expand, "mw", mw),
                mock.patch.object(self.expand, "_ours", return_value=True),
                mock.patch.object(self.expand, "send") as send,
                mock.patch.object(self.expand.walk, "open_maia", lambda _: maia),
                mock.patch.object(self.expand.settings, "options", return_value=mock.Mock(maia_model=model)),
            ):
                self.expand._handle({"op": "from", "path": ["e2e4", "e7e5"], "move": "g1f3"})
            self.assertEqual(maia.close.call_count, bool(model))
            return [c.args[0] for c in send.call_args_list]

        self.assertEqual(answer(1), [{"type": "from", "move": "g1f3", "from": 2000}])
        self.assertEqual(answer(2), [])
        nothing = [{"type": "from", "move": "g1f3", "from": -1}]
        self.assertEqual(answer(1, model=""), nothing)
        with self.assertLogs(self.expand.log, "ERROR"):
            self.assertEqual(answer(1, policy=mock.Mock(side_effect=RuntimeError("boom"))), nothing)

    def test_a_played_game_is_told_when_its_request_fails(self):
        def answer(op, **opts):
            request = "knightly:" + json.dumps({"op": op, "id": 7, "path": [], "moves": []})
            mw = mock.Mock(**{"reviewer.state": "answer"})
            with (
                mock.patch.object(self.expand, "mw", mw),
                mock.patch.object(self.expand, "_ours", return_value=True),
                mock.patch.object(self.expand, "send") as send,
                mock.patch.object(self.expand.settings, "options", **opts),
            ):
                self.expand._on_message((False, None), request, mock.Mock(spec=self.expand.Reviewer))
            return send.call_args.args[0]

        not_set_up = {"return_value": mock.Mock(stockfish_path="")}
        found = answer("assess", **not_set_up)
        self.assertEqual((found["type"], found["id"]), ("assessed", 7))
        self.assertIn("Set up Stockfish", found["error"])
        self.assertEqual(answer("open", **not_set_up)["type"], "error")
        with self.assertLogs(self.expand.log, "ERROR"):
            found = answer("assess", side_effect=RuntimeError("boom"))
        self.assertEqual(found, {"type": "assessed", "id": 7, "error": "boom"})


if __name__ == "__main__":
    unittest.main()
