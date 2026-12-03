"""How many new cards the build may make: enough to keep the deck's queue of new cards full for today and for
`build.new_card_days` days more, counting the ones already waiting.

The add-on reads the deck (its new cards per day, the new cards studied today, the new cards not studied yet) and
publishes it here (`publish`), so the daemon, which has no collection, reads the same. Without it (the command
line, tests) the build makes `build.max_new_cards` per run.

    want = per_day · (1 + new_card_days) − studied today − waiting (in the deck, and in the outbox)

With 20 a day, 1 day more, 8 studied today and 10 waiting: 40 − 8 − 10 = 22 (2 for today and 20 for tomorrow).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from .config import Config

KEY = "new_card_queue"  # kv: the deck's queue of new cards, published by the add-on
NOTE = "note"  # the outbox kind of a note (supervisor.NOTE)


@dataclass(frozen=True)
class Queue:
    per_day: int  # the deck's new cards per day (its limit for today)
    studied: int  # new cards studied today
    waiting: int  # new cards in the deck not studied yet (not suspended or buried)


def publish(cache, queue: Queue) -> None:
    if cache.get(KEY) != asdict(queue):
        cache.set(KEY, asdict(queue))


def read(cache) -> Queue | None:
    d = cache.get(KEY)
    return Queue(**d) if d else None


def in_outbox(cache) -> int:
    """New cards made but not in the collection yet."""
    return sum(int(d.get("new_cards", 0)) for _seq, kind, d in cache.outbox() if kind == NOTE)


def want(cfg: Config, queue: Queue | None, outbox: int = 0) -> int:
    """New cards to make now (0: the queue is full). None queue: `build.max_new_cards`."""
    if queue is None:
        return cfg.build.max_new_cards
    days = max(0.0, cfg.build.new_card_days)
    return max(0, math.ceil(queue.per_day * (1 + days)) - queue.studied - queue.waiting - outbox)


def target(cfg: Config, cache) -> int:
    """`want` from what the add-on published last, and the outbox."""
    queue = read(cache)
    return want(cfg, queue, in_outbox(cache) if queue is not None else 0)
