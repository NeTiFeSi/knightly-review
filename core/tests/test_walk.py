"""The run loop, with the annotation itself stubbed out: order, resuming, failures and whose games count."""

import threading
from pathlib import Path

import pytest
from helpers import game, logged
from knightly import http, pgnfiles, walk
from knightly.options import Account, Options


@pytest.fixture
def opts(tmp_path):
    return Options(
        accounts=[Account("lichess", "me")], pgn_dir=str(tmp_path / "out"), stockfish_path="sf", maia_model="m"
    )


@pytest.fixture
def failing():
    """The games whose annotation fails, by id."""
    return set()


@pytest.fixture
def seen(cache, failing, mocker):
    """The games annotated, by id, of the three in the cache."""
    games = [("old", 1000), ("new", 3000), ("mid", 2000)]
    cache.put_games([game(id=i, end_ts=t, time_class="blitz") for i, t in games], user="me")
    ids = []

    def annotate(g, *_):
        if g.id in failing:
            raise RuntimeError("boom")
        ids.append(g.id)
        return pgnfiles.of_game(g)

    mocker.patch.object(walk, "fetch", return_value=None)
    mocker.patch.object(walk, "open_engine")
    mocker.patch.object(walk, "open_maia")
    mocker.patch.object(walk, "annotate_one", annotate)
    return ids


def test_newest_first(opts, cache, seen):
    res = walk.run(opts, cache)
    assert seen == ["new", "mid", "old"]
    assert len(res.written) == 3


@pytest.mark.usefixtures("seen")
def test_old_comments_are_put_on_the_scale_of_the_site_once(opts, cache, tmp_path, mocker):
    rescaled = mocker.patch.object(walk.rescale, "folder", return_value=([Path("a"), Path("b")], True))
    told = []
    for _ in range(2):
        walk.run(opts, cache, on_file=told.append)
    assert rescaled.call_count == 1
    assert told[0] == Path("b")
    assert len(told) == 4
    opts.pgn_dir = str(tmp_path / "other")
    walk.run(opts, cache)
    assert rescaled.call_count == 2


@pytest.mark.usefixtures("seen")
def test_old_comments_that_could_not_be_changed_are_tried_again(opts, cache, mocker):
    rescaled = mocker.patch.object(walk.rescale, "folder", return_value=([], False))
    for _ in range(2):
        walk.run(opts, cache)
    assert rescaled.call_count == 2


def test_resumes(opts, cache, seen):
    walk.run(opts, cache, limit=1)
    walk.run(opts, cache)
    assert seen == ["new", "mid", "old"]


def test_a_game_that_fails_does_not_stop_the_run(opts, cache, seen, failing, caplog):
    failing.add("mid")
    res = walk.run(opts, cache)
    assert logged(caplog) == {"knightly.walk"}
    assert seen == ["new", "old"]
    assert len(res.warnings) == 1


def test_cancel(opts, cache, seen):
    ev = threading.Event()
    with pytest.raises(http.Cancelled):
        walk.run(opts, cache, cancel=ev, on_file=lambda _: ev.set())
    assert seen == ["new"]


def test_side(opts):
    assert walk.side(game(), opts)
    assert not walk.side(game(white="x", black="ME"), opts)
    assert walk.side(game(white="x", black="y"), opts) is None


def test_old_settings_drop_other_players():
    o = Options.from_dict(
        {"accounts": [{"source": "lichess", "name": "rival", "role": "other"}, {"source": "lichess", "name": "me"}]}
    )
    assert o.accounts == [Account("lichess", "me")]


def test_an_engine_that_cannot_be_configured_is_closed(mocker):
    engine = mocker.Mock(options={"Hash": None})
    engine.configure.side_effect = TimeoutError
    mocker.patch.object(walk.chess.engine.SimpleEngine, "popen_uci", return_value=engine)
    with pytest.raises(TimeoutError):
        walk.open_engine(Options(stockfish_path="sf"))
    engine.close.assert_called_once()


def test_a_new_file_says_where_the_game_ended(mocker, caplog):
    mocker.patch.object(walk, "Annotator")
    mocker.patch.object(walk.summary, "add", side_effect=ValueError)
    pg = walk.annotate_one(game(), Options(), None, None, threading.Event())
    assert logged(caplog) == {"knightly.walk"}
    assert ["[%end]" in n.comment for n in pg.mainline()] == [False, True]
