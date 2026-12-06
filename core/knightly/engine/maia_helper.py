"""Maia-3 in a Python that has the `maia3` package (CSSLab's code, torch): run by `maia.PythonMaia`, standalone (it
imports nothing of knightly, as it runs in another Python).

One JSON request per line on stdin, one JSON reply per line on stdout:
  {"ping": true}                                       → {"ok": true}  (the model is loaded first)
  {"positions": [{"fens": [...], "move": "e2e4"}, ...], → {"ll": [[log p(move | elo) for each elo], ...]}
   "elos": [400, 500, ...]}
`fens`: the boards up to the position, oldest first, the current one last (at most 8 are used).
Errors come back as {"error": "..."}.
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import sys
from collections import deque


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="maia3-5m")
    ap.add_argument("--device", default=None)
    args = ap.parse_args()

    # Through importlib: the add-on's build rewrites `import chess` to its own bundled copy (addon/vendoring.py),
    # which this script, run by another Python, can't reach. That Python's own python-chess is the one to use.
    chess = importlib.import_module("chess")
    import torch
    from maia3.cache import resolve_checkpoint_path
    from maia3.dataset import get_historical_tokens, get_legal_moves_mask, tokenize_board
    from maia3.uci import load_model, parse_args
    from maia3.utils import get_all_possible_moves, mirror_move

    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    cfg = parse_args(["--model", args.model, "--device", device, "--no-use-amp"])
    cfg.checkpoint_path = resolve_checkpoint_path(cfg.model_spec)
    model = load_model(cfg)
    index = {m: i for i, m in enumerate(get_all_possible_moves())}

    @torch.no_grad()
    def log_probs(positions, elos):
        toks, masks, targets = [], [], []
        for p in positions:
            boards = [chess.Board(f) for f in p["fens"]][-cfg.history :]
            hist = deque((tokenize_board(b) for b in boards), maxlen=cfg.history)
            board, move = boards[-1], p["move"]
            toks.append(get_historical_tokens(hist, cfg, 0.0, 0.0, 0.0, 0.0))
            masks.append(get_legal_moves_mask(board, index))
            targets.append(index[move if board.turn == chess.WHITE else mirror_move(move)])
        n, k = len(toks), len(elos)
        t, m, y = torch.stack(toks), torch.stack(masks), torch.tensor(targets)
        ratings = torch.tensor(elos, dtype=torch.long).repeat(n)
        rows = t.repeat_interleave(k, 0)
        out = []
        for a in range(0, len(rows), 512):
            logits = model(
                rows[a : a + 512].to(device), ratings[a : a + 512].to(device), ratings[a : a + 512].to(device)
            )
            out.append(logits[0].float().cpu())
        logits = torch.cat(out).masked_fill(~m.repeat_interleave(k, 0), float("-inf"))
        lp = torch.log_softmax(logits, -1).gather(1, y.repeat_interleave(k).unsqueeze(1)).view(n, k)
        return lp.tolist()

    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
            reply = {"ok": True} if req.get("ping") else {"ll": log_probs(req["positions"], req["elos"])}
        except Exception as e:  # one bad request doesn't end the helper
            logging.getLogger("maia_helper").exception("request failed")
            reply = {"error": f"{type(e).__name__}: {e}"}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
