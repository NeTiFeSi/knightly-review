"""The explanation audit (#96): 60 positions of the bench fixtures (levels 850, 1500
and 2400: 19 to 21 each, spread over the games; `tests/fixtures/why_audit.jsonl`) and 26 of a second bench (levels
1000 and 2200; `why_audit_2.jsonl`), the played and the best move of each card, every text labelled correct,
misleading or wrong: Claude labelled them first, and the user's review replaces those labels (`by`). It checks the facts (`explain.facts`):
the win-rate-and-line text of a move without one is true by construction.

A text that changes fails here until its label is looked at again: update the text in the file and set its label
(`by`: who labelled it). Precision (correct / texts shown) must stay at 90 % or more; coverage (moves with a text)
is not required, and is given with the precision when the test fails."""

import json
import unittest

import chess
from helpers import FIXTURES
from knightly.explain import facts
from knightly.model import CardSpec, Choice, Score

AUDIT = FIXTURES / "why_audit.jsonl"
AUDIT_2 = FIXTURES / "why_audit_2.jsonl"
PRECISION = 0.9


def _choice(d: dict) -> Choice:
    return Choice(move=d["move"], nag=d["nag"], score=Score.from_json(d["score"]), pv=tuple(d["pv"]))


def cards(path=AUDIT) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def texts(c: dict) -> dict[str, str]:
    root = chess.Board(c["fen_before"])
    if c["last"]:
        root.push_uci(c["last"])
    spec = CardSpec(
        fen_key="",
        ply=root.ply(),
        played=_choice(c["played"]),
        alternatives=[_choice(a) for a in c["alternatives"]],
        loss=0.0,
        motifs=list(c["motifs"]),
    )
    return facts(root, spec)


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.first = cards()
        self.cards = self.first + cards(AUDIT_2)

    def test_the_set_has_about_twenty_positions_per_level(self):
        levels = [c["level"] for c in self.first]
        self.assertEqual(len(self.first), 60)
        self.assertTrue(all(19 <= levels.count(lv) <= 21 for lv in set(levels)), levels)

    def test_the_texts_are_the_labelled_ones(self):
        for c in self.cards:
            now = texts(c)
            for it in c["items"]:
                with self.subTest(card=c["id"], move=it["san"]):
                    self.assertEqual(now[it["move"]], it["text"], "a text changed: label it again in its fixture")
                    self.assertEqual(it["label"] is None, not it["text"], "every text shown has a label")

    def test_precision(self):
        shown = [it for c in self.cards for it in c["items"] if it["text"]]
        correct = sum(it["label"] == "correct" for it in shown)
        coverage = len(shown) / sum(len(c["items"]) for c in self.cards)
        self.assertTrue(shown, "no audited move has a text")
        self.assertGreaterEqual(
            correct / len(shown), PRECISION, f"precision {correct}/{len(shown)}, coverage {coverage:.0%}"
        )


if __name__ == "__main__":
    unittest.main()
