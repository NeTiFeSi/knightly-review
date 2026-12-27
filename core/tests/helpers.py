"""Shared by the tests: fixture paths, fake HTTP, games, and a scripted engine and Maia-3."""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path

import chess
import chess.engine
import chess.pgn
from knightly.engine.search import Searcher
from knightly.model import Game
from knightly.tree import Annotator

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status_code = status
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = headers or {}
        self.text = self._body.decode()

    def json(self):
        return json.loads(self._body)

    def iter_lines(self):
        return iter(io.BytesIO(self._body).read().splitlines())

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


class FakeSession:
    """Answers GETs from a list of (url-substring, response) rules, recording each request."""

    def __init__(self, rules):
        self.rules = rules
        self.requests = []
        self.headers = {}

    def get(self, url, **kw):
        self.requests.append((url, kw))
        for i, (frag, resp) in enumerate(self.rules):
            if frag in url:
                if isinstance(resp, list):
                    return resp.pop(0) if len(resp) > 1 else resp[0]
                return resp
        return FakeResponse(404, b"{}")

    def post(self, url, **kw):
        return self.get(url, **kw)


# 1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6 — the Najdorf.
SICILIAN = ["e2e4", "c7c5", "g1f3", "d7d6", "d2d4", "c5d4", "f3d4", "g8f6", "b1c3", "a7a6"]


def game_from(moves: list[str], *, white: bool, **kw) -> Game:
    base = {
        "source": "lichess",
        "id": "g1",
        "url": "",
        "white": "me",
        "black": "you",
        "white_elo": "",
        "black_elo": "",
        "result": "*",
        "end_ts": 0,
        "time_class": "blitz",
        "rated": True,
        "event": "",
        "user_is_white": white,
        "moves": moves,
    }
    return Game(**{**base, **kw})


def read(pgn: str) -> chess.pgn.Game:
    return chess.pgn.read_game(io.StringIO(pgn))


def logged(caplog, level: int = logging.ERROR) -> set[str]:
    """The loggers that said something of that level or above."""
    return {r.name for r in caplog.records if r.levelno >= level}


def game(**kw):
    base = {
        "source": "lichess",
        "id": "abcd1234",
        "url": "https://lichess.org/abcd1234",
        "white": "me",
        "black": "you",
        "user_is_white": True,
        "end_ts": 1_700_000_000,
        "result": "1-0",
        "moves": ["e2e4", "e7e5"],
        "clocks": [180.0, 179.0],
    }
    return Game(**{**base, **kw})


class Engine:
    """Every move is worth `default` centipawns for the side to move, unless `table` names it (by the SAN moves that
    lead to it, space separated)."""

    def __init__(self, table=None, default=0):
        self.table, self.default = table or {}, default

    def _score(self, board, move):
        b = board.root()
        path = []
        for m in [*board.move_stack, move]:
            path.append(b.san(m))
            b.push(m)
        v = self.table.get(" ".join(path), self.default)
        score = v if isinstance(v, chess.engine.Score) else chess.engine.Cp(v)
        return chess.engine.PovScore(score, board.turn)

    def analyse(self, board, limit, multipv, root_moves=None):
        moves = root_moves or list(board.legal_moves)
        scored = sorted(
            ((self._score(board, m), m) for m in moves),
            key=lambda x: (x[0].relative.score(mate_score=100000), x[1].uci()),
            reverse=True,
        )
        return [{"score": s, "pv": [m]} for s, m in scored[:multipv]]


class Maia:
    """`pick(board)` gives the moves with probability, the rest of the legal moves share what is left."""

    def __init__(self, pick=None):
        self.pick = pick or (lambda b: {})

    def policy(self, board, self_elo, oppo_elo):
        named = {board.parse_san(s): p for s, p in self.pick(board).items()}
        rest = [m for m in board.legal_moves if m not in named]
        left = max(0.0, 1 - sum(named.values()))
        out = [*named.items(), *((m, left / len(rest)) for m in rest)]
        return sorted(out, key=lambda x: (-x[1], x[0].uci()))


def top(n):
    """The first `n` legal moves (by UCI) share 90 % of the probability."""

    def pick(board):
        moves = sorted(board.legal_moves, key=lambda m: m.uci())[:n]
        return {board.san(m): 0.9 / n for m in moves}

    return pick


def known(board):
    """At the start e4 and d4 are common moves (no !!); elsewhere the first legal move is."""
    return {"e4": 0.45, "d4": 0.45} if board.fen() == chess.STARTING_FEN else top(1)(board)


def annotate(pgn, table, maia=None, default=-400):
    game = read(pgn)
    Annotator(Searcher(Engine(table, default), 1), maia or Maia(known), {True: 1500, False: 1400}).annotate(game)
    return game


def depth(node):
    return max((1 + depth(c) for c in node.variations), default=0)


# 1. f3 is scripted as a blunder; e4 and d4 are the only moves that hold
BLUNDER = {"e4": 30, "d4": 25, "f3": -300}
