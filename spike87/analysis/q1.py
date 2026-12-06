"""#87 Q1: Stockfish lite (WASM under node) with node / depth / time limits vs full Stockfish 19 at depth 20, on
judging a move: win% lost = win%(position, best) - win%(after the move), from the mover's side.
300 fixture positions (fixture player to move, ply >= 10); two moves each: the move played and full SF's second best."""
import chess, chess.engine, chess.pgn, json, math, random, time, sys, glob, os
S = "/tmp/claude-1000/s/846607022858/scratchpad/"
FIX = "/home/felipe/Projetos/knightly-review/.claude/worktrees/bench-tree-expansion/core/tests/fixtures/bench/"
LITE = "/home/felipe/Projetos/knightly-review/.claude/worktrees/spike-87/spike87/node_modules/stockfish/bin/stockfish-19-lite-single.js"
def wp(info, pov):
    w = info["wdl"].pov(pov); return (w.wins + w.draws / 2) / 1000
def lich(info, pov):
    s = info["score"].pov(pov)
    if s.is_mate(): return 1.0 if s.mate() > 0 else 0.0
    return 1 / (1 + math.exp(-0.00368208 * max(-1000, min(1000, s.score()))))
def judge(eng, fen, move, limit):
    b = chess.Board(fen); pov = b.turn; g = object()
    t = time.time()
    a = eng.analyse(b, limit, game=g)
    b.push_uci(move)
    a2 = None
    if b.is_game_over():
        o = b.outcome(); aw = al = 1.0 if o.winner == pov else 0.0 if o.winner is not None else 0.5
    else:
        a2 = eng.analyse(b, limit, game=g); aw, al = wp(a2, pov), lich(a2, pov)
    return dict(lw=wp(a, pov) - aw, ll=lich(a, pov) - al, dt=time.time() - t,
                nodes=a.get("nodes", 0) + (a2.get("nodes", 0) if a2 else 0))
mode = sys.argv[1]
if mode == "positions":
    pos = []
    for f in sorted(glob.glob(FIX + "*.pgn")):
        label = os.path.basename(f)[:-4]; fh = open(f)
        while (g := chess.pgn.read_game(fh)):
            white = g.headers["White"] == label; b = g.board()
            for ply, m in enumerate(g.mainline_moves()):
                if ply >= 10 and (b.turn == chess.WHITE) == white: pos.append(dict(label=label, fen=b.fen(), played=m.uci()))
                b.push(m)
    random.seed(87); sample = random.sample(pos, 300)
    eng = chess.engine.SimpleEngine.popen_uci("stockfish"); eng.configure({"Threads": 6, "Hash": 512, "UCI_ShowWDL": True})
    out = []
    for i, p in enumerate(sample):
        mp = eng.analyse(chess.Board(p["fen"]), chess.engine.Limit(depth=20), multipv=2, game=object())
        moves = [p["played"]] + [m["pv"][0].uci() for m in mp[1:] if m["pv"][0].uci() != p["played"]]
        for mv in moves:
            j = judge(eng, p["fen"], mv, chess.engine.Limit(depth=20))
            out.append(dict(p, move=mv, kind="played" if mv == p["played"] else "second", truth=j))
        if i % 50 == 0: print(i, file=sys.stderr, flush=True)
    eng.quit(); json.dump(out, open(S + "q1_truth.json", "w"))
else:  # lite runs: one limit per call, e.g. nodes=30000
    k, v = mode.split("="); limit = chess.engine.Limit(**{k: float(v) if k == "time" else int(v)})
    items = json.load(open(S + "q1_truth.json"))
    eng = chess.engine.SimpleEngine.popen_uci(["node", LITE]); eng.configure({"UCI_ShowWDL": True, "Hash": 16})
    res = []
    for i, it in enumerate(items):
        r = dict(lite=judge(eng, it["fen"], it["move"], limit))
        if i % 4 == 0: r["again"] = judge(eng, it["fen"], it["move"], limit)  # stability, a fresh game each time
        res.append(r)
    eng.quit(); json.dump(res, open(S + f"q1_{k}_{v}.json", "w"))
