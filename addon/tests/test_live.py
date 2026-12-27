"""The searches behind the back of a card, with stand-ins for the engines."""

import threading
from unittest.mock import MagicMock, Mock

import pytest
from knightly_review import engine
from knightly_review import live as module
from knightly_review.vendor import chess
from knightly_review.vendor.knightly.options import Options

uci = chess.Move.from_uci


@pytest.fixture
def opts():
    return Options(stockfish_path="sf")


@pytest.fixture(autouse=True)
def open_engine(tmp_path, mocker):
    """No engine, no model, and none of the user's files."""
    mocker.patch.object(module.settings, "USER_FILES", tmp_path)
    mocker.patch.object(module.settings, "CACHE_PATH", tmp_path / "cache.sqlite")
    mocker.patch.object(module.walk, "open_maia")
    return mocker.patch.object(module.walk, "open_engine")


@pytest.fixture
def shared(mocker):
    return mocker.patch.object(module, "shared", engine.SharedEngine())


@pytest.fixture
def make_live(opts, shared, mocker):
    """Makes the live analysis of a card, with this in place of its searches."""
    made = []

    def make(analyse):
        mocker.patch.object(module.Live, "_analyse", analyse)
        made.append(module.Live(opts, {}, True, Mock()))
        return made[-1]

    yield make
    for live in made:
        live.close()


def test_held_analysis_leaves_the_engine_and_comes_back(make_live, shared, opts):
    started = threading.Semaphore(0)

    def analyse(live, _engine, _maia, _cache, generation, *_):
        started.release()
        while live._current(generation):
            threading.Event().wait(0.005)

    live = make_live(analyse)
    live.look("board", [])
    assert started.acquire(timeout=5)
    live.hold(True)
    with shared.use(opts):
        pass
    assert not started.acquire(timeout=0.2)
    live.hold(False)
    assert started.acquire(timeout=5)


def test_live_analysis_closed_while_it_waits_opens_no_engine(make_live, shared, open_engine):
    live = make_live(lambda *_: None)
    with shared._turn(None):
        live.look("board", [])
        while live._target is not None:
            threading.Event().wait(0.005)
        live.close()
    with shared._turn(lambda: None):
        pass
    for thread in threading.enumerate():
        if thread.name == "knightly-live":
            thread.join(5)
    open_engine.assert_not_called()


def test_the_live_analysis_starts_again_after_a_failure_when_asked(make_live, caplog):
    tried = threading.Semaphore(0)
    fails = [True, True, False]

    def analyse(*_):
        tried.release()
        if fails.pop(0):
            raise RuntimeError("engine process died")

    live = make_live(analyse)
    for errors in (1, 2, 2):
        live.look("board", [])
        assert tried.acquire(timeout=5)
        assert not tried.acquire(timeout=0.1)  # not by itself
        assert live.listener.failed.call_count == errors
    assert {(r.name, r.levelname) for r in caplog.records} == {(module.log.name, "ERROR")}
    generation, message = live.listener.failed.call_args_list[0].args
    assert generation == 1
    assert "engine process died" in message


def test_maias_moves_are_judged_among_themselves_on_the_players_turn(make_live):
    scores = {uci("e2e4"): 30, uci("d2d4"): 25, uci("f2f3"): -300}
    asked = []

    def analysis(board, _limit, multipv, root_moves):
        asked.append(root_moves and [m.uci() for m in root_moves])
        moves = [m for m in scores if m in (root_moves or board.legal_moves)][:multipv]
        infos = [{"pv": [m], "score": chess.engine.PovScore(chess.engine.Cp(scores[m]), True)} for m in moves]
        running = MagicMock(multipv=infos)
        running.__enter__.return_value = running
        return running

    policy = [(uci("f2f3"), 0.6), (uci("d2d4"), 0.3), (uci("e2e4"), 0.1)]
    for mine, searched in ((True, [None, ["f2f3", "d2d4", "e2e4"]]), (False, [None])):
        live = make_live(lambda *_: None)
        live.mine, live._generation = mine, 1
        asked.clear()
        for _ in range(2):  # the second time it is known
            live._judge_replies(Mock(analysis=analysis), 1, chess.Board(), policy)
        assert asked == searched
        assert live.listener.replied.call_count == 2
        found = {m["uci"]: m["nag"] for m in live.listener.replied.call_args.args[1]}
        assert found == {"d2d4": 1, "f2f3": 4}
    live = make_live(lambda *_: None)
    live.mine, live._generation = True, 1
    live._judge_replies(Mock(analysis=analysis), 1, chess.Board(), [(uci("e2e4"), 0.99)])
    assert [m["nag"] for m in live.listener.replied.call_args.args[1]] == [1]  # marked, though it is the only one


def test_threats_are_found_for_the_side_that_is_not_to_move(make_live):
    board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2")  # Nxe5 is threatened
    scores = {"f3e5": 200, "d2d4": 90, "a2a3": 40}
    asked = []

    def analysis(at, _limit, multipv, root_moves):
        asked.append((at.turn, multipv, root_moves and [m.uci() for m in root_moves]))
        moves = [m.uci() for m in root_moves] if root_moves else list(scores)[:2] if at.turn else ["b8c6"]
        infos = [
            {
                "pv": [uci(m)],
                "score": chess.engine.PovScore(chess.engine.Cp(scores.get(m, 40)), True),
            }
            for m in moves
        ]
        running = MagicMock(multipv=infos)
        running.__enter__.return_value = running
        return running

    live = make_live(lambda *_: None)
    live._generation = 1
    live.ratings = {chess.WHITE: 1500, chess.BLACK: 1500}
    maia = Mock(policy=lambda *_: [(uci("a2a3"), 0.7), (uci("f3e5"), 0.2)])
    for _ in range(2):  # the second time they are known
        live._find_threats(Mock(analysis=analysis), maia, 1, board)
    assert asked == [(False, 1, None), (True, 5, None), (True, 1, ["a2a3"])]
    (threat,) = live.listener.threatened.call_args.args[1]
    assert (threat["uci"], threat["expected"]) == ("f3e5", True)
    assert live.listener.threatened.call_count == 2


def test_maia_is_opened_again_after_a_failure_or_with_another_model(opts, mocker):
    opts.maia_model = "a"
    mocker.patch.object(module.walk, "open_maia", side_effect=lambda _: object())
    maia = module.Maia(opts)
    first = maia.get()
    assert maia.get() is first
    opts.maia_model = "b"
    second = maia.get()
    assert second is not first
    maia.drop()
    assert maia.get() is not second


def test_a_dead_engine_does_not_stop_who_asks_for_the_next(make_live):
    live = make_live(lambda *_: None)
    live._search = Mock()
    live._search.stop.side_effect = RuntimeError("engine event loop dead")
    for ask in (live._interrupt, live.pause, lambda: live.look("board", []), live.close):
        ask()
    assert live._search.stop.call_count == 4
