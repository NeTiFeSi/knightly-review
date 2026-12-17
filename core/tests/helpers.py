"""Shared by the tests: fixture paths and fake HTTP."""

from __future__ import annotations

import io
import json
from pathlib import Path

from knightly.model import Game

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
# 1. e4 e6 2. d4 d5
FRENCH = ["e2e4", "e7e6", "d2d4", "d7d5"]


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
