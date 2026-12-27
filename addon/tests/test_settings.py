"""When the add-on counts as set up."""

from knightly_review.settings import configured


def test_needs_an_account_stockfish_and_maia():
    me = [{"source": "lichess", "name": "me"}]
    assert configured({"accounts": me, "stockfish_path": "sf", "maia_model": "m"})
    assert not configured({"accounts": [], "stockfish_path": "sf", "maia_model": "m"})
    assert not configured({"accounts": me, "maia_model": "m"})
    assert not configured({"accounts": me, "stockfish_path": "sf"})
