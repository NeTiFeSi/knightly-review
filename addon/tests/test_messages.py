"""The card's messages to the add-on (kr:hello): which window shows the card (#94: only the reviewer grades)."""

from __future__ import annotations

import unittest
from unittest import mock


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

    def test_other_messages_are_left_alone(self):
        self.assertEqual(self.kr.on_js_message((False, None), "other", object()), (False, None))


if __name__ == "__main__":
    unittest.main()
