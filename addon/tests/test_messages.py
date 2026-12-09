"""The card's messages to the add-on (kr:hello): which window shows the card (#94: only the reviewer grades)."""

from __future__ import annotations

import importlib.util
import unittest
from unittest import mock


@unittest.skipUnless(importlib.util.find_spec("aqt"), "needs aqt (Anki's GUI package)")
class HelloTest(unittest.TestCase):
    def setUp(self):
        import knightly_review as kr

        self.kr = kr

    def test_hello_says_which_window_shows_the_card(self):
        from aqt.browser.previewer import Previewer
        from aqt.reviewer import Reviewer

        reviewer = mock.Mock(spec=Reviewer)
        previewer = mock.Mock(spec=Previewer)
        previewer.card.return_value = object()
        for context, where in ((reviewer, "reviewer"), (previewer, "previewer"), (object(), "other")):
            handled, reply = self.kr.on_js_message((False, None), "kr:hello", context)
            self.assertTrue(handled)
            self.assertEqual((reply["kr"], reply["where"]), (1, where))

    def test_a_one_time_note_is_kept_by_the_add_on(self):
        from knightly_review import settings

        stored = {}
        with (
            mock.patch.object(settings, "load", side_effect=lambda: dict(stored)),
            mock.patch.object(settings, "save", side_effect=stored.update),
        ):
            self.assertEqual(self.kr.on_js_message((False, None), "kr:hello", object())[1]["seen"], [])
            self.assertEqual(self.kr.on_js_message((False, None), "kr:seen:autograde", object()), (True, {"ok": True}))
            self.kr.on_js_message((False, None), "kr:seen:autograde", object())
            self.assertEqual(self.kr.on_js_message((False, None), "kr:hello", object())[1]["seen"], ["autograde"])
            self.assertFalse(self.kr.on_js_message((False, None), "kr:seen:other", object())[1]["ok"])

    def test_other_messages_are_left_alone(self):
        self.assertEqual(self.kr.on_js_message((False, None), "other", object()), (False, None))


if __name__ == "__main__":
    unittest.main()
