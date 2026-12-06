"""How many new cards the build makes: what the deck's queue lacks for today and `new_card_days` more."""

import unittest

from knightly import newcards
from knightly.config import Config
from knightly.newcards import Queue
from test_core import tmpcache


def cfg(**kw) -> Config:
    return Config.from_dict({"lichess_user": "x", **kw})


class WantTest(unittest.TestCase):
    def test_the_users_example(self):
        # 20 a day, 1 day more, 8 studied today, 10 waiting: 2 for today and 20 for tomorrow
        self.assertEqual(newcards.want(cfg(), Queue(per_day=20, studied=8, waiting=10)), 22)

    def test_a_full_queue_wants_none(self):
        self.assertEqual(newcards.want(cfg(), Queue(per_day=20, studied=0, waiting=45)), 0)

    def test_the_days_scale_the_reserve(self):
        q = Queue(per_day=10, studied=0, waiting=0)
        self.assertEqual(newcards.want(cfg(new_card_days=0), q), 10)  # today only
        self.assertEqual(newcards.want(cfg(new_card_days=2.5), q), 35)

    def test_the_outbox_counts_as_waiting(self):
        self.assertEqual(newcards.want(cfg(), Queue(per_day=20, studied=8, waiting=10), outbox=5), 17)

    def test_without_the_decks_numbers_max_new_cards(self):
        self.assertEqual(newcards.want(cfg(max_new_cards=7), None), 7)

    def test_published_and_read_with_the_outbox(self):
        c = tmpcache(self)
        self.assertEqual(newcards.target(cfg(max_new_cards=7), c), 7)
        newcards.publish(c, Queue(per_day=20, studied=8, waiting=10))
        c.outbox_put("note", {"key": "k", "new_cards": 2})
        self.assertEqual(newcards.target(cfg(), c), 20)


if __name__ == "__main__":
    unittest.main()
