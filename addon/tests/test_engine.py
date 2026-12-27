"""The one Stockfish the add-on's parts take turns on, with a stand-in engine."""

import threading
from unittest.mock import MagicMock, Mock

import pytest
from knightly_review import engine
from knightly_review.vendor.knightly import http


class Options:
    stockfish_path, hash_mb = "stockfish", 16

    def engine_threads(self):
        return 1


@pytest.fixture
def opened(mocker):
    """The engines started, one after another."""
    engines = []

    def start(_opts):
        engines.append(MagicMock())
        return engines[-1]

    mocker.patch.object(engine.walk, "open_engine", start)
    return engines


@pytest.fixture
def shared(opened):
    return engine.SharedEngine()


def test_one_process_for_every_use(shared, opened):
    with shared.use(Options()) as first:
        pass
    shared.per_search(Options(), threading.Event()).analyse("board", Mock(time=1), multipv=2)
    assert len(opened) == 1
    first.analysis.assert_called_once()


def test_a_long_use_gives_way_to_a_short_one(shared):
    inside, stop, order = threading.Event(), threading.Event(), []

    def long():
        with shared.use(Options(), stop.set):
            inside.set()
            stop.wait(5)
            order.append("long left")

    thread = threading.Thread(target=long)
    thread.start()
    inside.wait(5)
    with shared.use(Options()):
        order.append("short")
    thread.join(5)
    assert order == ["long left", "short"]


def test_new_settings_or_a_failure_replace_the_process(shared, opened):
    with shared.use(Options()):
        pass
    opts = Options()
    opts.hash_mb = 32
    with pytest.raises(RuntimeError), shared.use(opts):
        raise RuntimeError("died")
    with shared.use(opts):
        pass
    assert len(opened) == 3
    assert [e.close.call_count for e in opened] == [1, 1, 0]


def test_a_process_that_died_while_idle_is_replaced(shared):
    with shared.use(Options()) as first:
        pass
    first.ping.side_effect = RuntimeError("dead")
    with shared.use(Options()) as second:
        assert second is not first
    first.close.assert_called_once()


def test_nothing_that_waited_starts_it_again_after_close(shared, opened):
    cancel, raised = threading.Event(), []

    def late():
        with pytest.raises(http.Cancelled):
            shared.per_search(Options(), cancel).analyse("board", Mock(time=1), multipv=2)
        raised.append(True)

    with shared.use(Options()) as first:
        thread = threading.Thread(target=late)
        thread.start()
        cancel.set()
        closed = threading.Event()
        first.close.side_effect = closed.set
        shared.close()
    thread.join(5)
    assert closed.wait(5)
    assert (raised, len(opened)) == ([True], 1)


def test_stopping_ends_the_search_that_is_running(shared):
    running, stopped, raised = threading.Event(), threading.Event(), []
    with shared.use(Options()) as first:
        pass
    search = MagicMock()
    search.wait.side_effect = lambda: (running.set(), stopped.wait(5))
    search.stop.side_effect = stopped.set
    first.analysis.return_value = search
    grower = shared.per_search(Options(), threading.Event())

    def work():
        with pytest.raises(http.Cancelled):
            grower.analyse("board", Mock(time=1), multipv=2)
        raised.append(True)

    thread = threading.Thread(target=work)
    thread.start()
    assert running.wait(5)
    grower.stop()
    thread.join(5)
    assert (raised, first.close.call_count) == ([True], 0)


def test_short_uses_get_their_turn_in_order(shared):
    order = []

    def one():
        with shared.use(Options()):
            order.append("one")

    thread = threading.Thread(target=one)
    with shared.use(Options()):
        thread.start()
        while not shared._waiting:
            threading.Event().wait(0.005)
    with shared.use(Options()):  # asks again at once, but after the one that waited
        order.append("again")
    thread.join(5)
    assert order == ["one", "again"]


def test_an_interrupt_that_fails_leaves_nothing_in_the_queue(shared):
    inside, leave = threading.Event(), threading.Event()

    def long():
        with shared.use(Options(), Mock(side_effect=RuntimeError("dead"))):
            inside.set()
            leave.wait(5)

    thread = threading.Thread(target=long)
    thread.start()
    inside.wait(5)
    with pytest.raises(RuntimeError), shared.use(Options()):
        pass
    assert not shared._waiting
    leave.set()
    thread.join(5)
