"""Your games by position, as the cards ask for them."""

import pytest
from knightly_review import games
from knightly_review.vendor.knightly.options import Account, Options


@pytest.fixture
def opts(tmp_path, mocker):
    mocker.patch.object(games, "_index", None)
    mocker.patch.object(games.settings, "CACHE_PATH", tmp_path / "cache.sqlite")
    return Options(accounts=[Account("lichess", "me")], pgn_dir=str(tmp_path))


@pytest.mark.parametrize(("days", "updates"), [(30, 2), (0, 1)])
def test_the_index_is_brought_up_to_date_when_the_day_changes(opts, mocker, days, updates):
    opts.history_days = days
    update = mocker.patch.object(games.database, "update")
    mocker.patch.object(games.time, "strftime", side_effect=["2026-12-20", "2026-12-20", "2026-12-21"])
    for _ in range(3):
        games.index(opts)
    assert update.call_count == updates


def test_other_filters_make_another_index(opts):
    first = games.index(opts)
    assert games.index(opts) is first
    opts.rated_only = not opts.rated_only
    assert games.index(opts) is not first
