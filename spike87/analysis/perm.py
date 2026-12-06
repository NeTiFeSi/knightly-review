import json, sqlite3, glob, chess, collections
pairs = same = 0; diffs = []
for f in glob.glob("/home/felipe/.cache/knightly/bench-81b/*.sqlite"):
    db = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
    for k, d in db.execute("select fen_key, data from game_evals"):
        L = json.loads(d).get("lines") or []
        if len(L) < 2: continue
        a, b = L[0], L[1]
        n = min(len(a["moves"]), len(b["moves"]))
        if n < 2: continue
        ma, mb = a["moves"][:n], b["moves"][:n]
        if sorted(ma) != sorted(mb) or ma == mb: continue
        ba, bb = chess.Board(k + " 0 1"), chess.Board(k + " 0 1")
        try:
            for m in ma: ba.push_uci(m)
            for m in mb: bb.push_uci(m)
        except Exception: continue
        if ba.board_fen() != bb.board_fen() or ba.turn != bb.turn: continue
        pairs += 1
        sa, sb = a["score"], b["score"]
        if (sa.get("cp"), sa.get("mate")) == (sb.get("cp"), sb.get("mate")): same += 1
        else: diffs.append(abs((sa.get("cp") or 0) - (sb.get("cp") or 0)))
print("multipv pairs whose first N moves are a permutation reaching the same position:", pairs, "| same score:", same)
if diffs: diffs.sort(); print("differences (cp): median", diffs[len(diffs)//2], "max", diffs[-1], "share >= 20cp", round(sum(d>=20 for d in diffs)/len(diffs),2))
