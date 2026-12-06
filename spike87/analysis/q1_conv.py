"""#87 Q1b: one long lite search per position (1M nodes), every completed iteration recorded (depth, nodes, ms, wdl,
cp/mate). From it, for any node budget, the lite verdict on a move can be read off."""
import chess, chess.engine, json, time, sys
S = "/tmp/claude-1000/s/846607022858/scratchpad/"
LITE = "/home/felipe/Projetos/knightly-review/.claude/worktrees/spike-87/spike87/node_modules/stockfish/bin/stockfish-19-lite-single.js"
items = json.load(open(S + "q1_truth.json"))
eng = chess.engine.SimpleEngine.popen_uci(["node", LITE]); eng.configure({"UCI_ShowWDL": True, "Hash": 16})
def trace(board, pov):
    out = []
    with eng.analysis(board, chess.engine.Limit(nodes=1_000_000), game=object()) as an:
        for info in an:
            if "wdl" in info and "score" in info and "pv" in info and not info.get("lowerbound") and not info.get("upperbound"):
                w = info["wdl"].pov(pov); s = info["score"].pov(pov)
                out.append([info.get("depth"), info.get("nodes"), info.get("time"), (w.wins + w.draws / 2) / 1000,
                            s.mate() if s.is_mate() else None, None if s.is_mate() else s.score()])
    return out
cache, res = {}, []
for i, it in enumerate(items):
    b = chess.Board(it["fen"]); pov = b.turn
    if it["fen"] not in cache: cache[it["fen"]] = trace(b, pov)
    b.push_uci(it["move"])
    after = None if b.is_game_over() else trace(b, pov)
    res.append(dict(before=cache[it["fen"]], after=after, outcome=None if after is not None else (1.0 if b.outcome().winner == pov else 0.0 if b.outcome().winner is not None else 0.5)))
    if i % 100 == 0: print(i, time.strftime("%T"), flush=True)
eng.quit(); json.dump(res, open(S + "q1_conv.json", "w"))
