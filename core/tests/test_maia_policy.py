import chess
import numpy as np
import pytest
from knightly.engine import maia


def test_history_oldest_first():
    b = chess.Board()
    for u in ("e2e4", "e7e5", "g1f3"):
        b.push_uci(u)
    h = maia.history_of(b)
    assert len(h) == 4
    assert h[0].fen() == chess.STARTING_FEN
    assert h[-1].fen() == b.fen()
    assert len(b.move_stack) == 3


def test_policy_is_over_the_legal_moves_at_both_ratings():
    seen = {}
    board = chess.Board()
    favourite = maia.move_index(board, "d2d4")

    class Session:
        def run(self, _names, feed):
            seen.update(feed)
            logits = np.zeros((1, len(maia.MOVES)), dtype=np.float32)
            logits[0, favourite] = 5
            return [logits]

    m = object.__new__(maia.OnnxMaia)
    m.session = Session()
    out = m.policy(board, 900, 2100)
    assert out[0][0] == chess.Move.from_uci("d2d4")
    assert {mv for mv, _ in out} == set(board.legal_moves)
    assert sum(p for _, p in out) == pytest.approx(1, abs=1e-7)
    assert (seen["self_elo"][0], seen["oppo_elo"][0]) == (900, 2100)
