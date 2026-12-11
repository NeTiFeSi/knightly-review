import json
import pathlib
import re
import unittest

from knightly import profiles

CARD_REF = (pathlib.Path(__file__).resolve().parents[2] / "card" / "src" / "cardRef.ts").read_text()
ADDON_DEFAULTS = json.loads(
    (pathlib.Path(__file__).resolve().parents[2] / "addon" / "knightly_review" / "config.json").read_text()
)
CARD_DEFAULTS = {
    "afterAnswer": "grade",
    "hints": True,
    "timed": False,
    "showClock": True,
    "evalOnPuzzleFront": False,
    "strictMate": False,
}


class ProfilesTest(unittest.TestCase):
    def name(self, config=None, card=None):
        return profiles.of(
            {**ADDON_DEFAULTS, **(config or {})}, {**CARD_DEFAULTS, **(card or {})}, ADDON_DEFAULTS, CARD_DEFAULTS
        )

    def test_the_defaults_are_serious(self):
        self.assertEqual(self.name(), profiles.SERIOUS)

    def test_every_profile_key_is_a_real_setting(self):
        for name, p in profiles.PROFILES.items():
            for k in p["config"]:
                self.assertIn(k, ADDON_DEFAULTS, f"{name}.{k}")
            for k in p["card"]:
                self.assertIn(k, CARD_DEFAULTS, f"{name}.{k}")

    def test_the_card_keys_are_the_cards_own(self):
        # The card's own DEFAULT_CONFIG (cardRef.ts) is the source of its settings' names.
        block = CARD_REF[CARD_REF.index("export const DEFAULT_CONFIG") :]
        names = set(re.findall(r"^\s+(\w+):", block.split("\n};")[0], re.MULTILINE))
        for name, p in profiles.PROFILES.items():
            for k in p["card"]:
                self.assertIn(k, names, f"{name}.{k}")

    def test_applying_a_profile_matches_it(self):
        for name in profiles.ORDER:
            cfg, card = profiles.apply(ADDON_DEFAULTS, CARD_DEFAULTS, name)
            self.assertEqual(profiles.of(cfg, card, ADDON_DEFAULTS, CARD_DEFAULTS), name)

    def test_one_changed_value_is_custom(self):
        cfg, card = profiles.apply(ADDON_DEFAULTS, CARD_DEFAULTS, profiles.CASUAL)
        cfg["max_puzzles_per_game"] = 2
        self.assertEqual(profiles.of(cfg, card, ADDON_DEFAULTS, CARD_DEFAULTS), profiles.CUSTOM)

    def test_a_key_no_profile_sets_does_not_make_custom(self):
        self.assertEqual(self.name({"stockfish_path": "/usr/bin/stockfish", "threads": 4}), profiles.SERIOUS)

    def test_coach_and_casual_are_told_apart(self):
        cfg, card = profiles.apply(ADDON_DEFAULTS, CARD_DEFAULTS, profiles.COACH)
        self.assertEqual(self.name(cfg, card), profiles.COACH)

    def test_a_value_the_user_changed_is_kept(self):
        cfg = {**ADDON_DEFAULTS, "max_puzzles_per_game": 5}
        new, _ = profiles.apply(cfg, {}, profiles.CASUAL, ADDON_DEFAULTS)
        self.assertEqual(new["max_puzzles_per_game"], 5)  # the user's own edit
        self.assertEqual(new["new_card_days"], 0.5)  # still the profile's, untouched by the user

    def test_a_card_value_the_user_changed_is_kept(self):
        card = {**CARD_DEFAULTS, "timed": True}
        _, new = profiles.apply(ADDON_DEFAULTS, card, profiles.CASUAL, ADDON_DEFAULTS, CARD_DEFAULTS)
        self.assertTrue(new["timed"])  # the user's own
        self.assertEqual(new["hints"], True)
        self.assertEqual(profiles.apply({}, {}, profiles.COACH)[1]["afterAnswer"], "flip")

    def test_an_unknown_profile_is_refused(self):
        with self.assertRaises(ValueError):
            profiles.apply({}, {}, "Expert")


if __name__ == "__main__":
    unittest.main()
