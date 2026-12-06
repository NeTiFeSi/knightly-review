import json, glob, math, statistics as st
S = "/tmp/claude-1000/s/846607022858/scratchpad/"
items = json.load(open(S + "q1_truth.json"))
PHONE_KNPS = 140
def lich_cp(cp, mate):
    if mate is not None: return 1.0 if mate > 0 else 0.0
    return 1 / (1 + math.exp(-0.00368208 * max(-1000, min(1000, cp))))
print("items", len(items), "| truth loss (SF WDL) >10pp:", sum(i["truth"]["lw"] > .10 for i in items), ">20pp:", sum(i["truth"]["lw"] > .20 for i in items))
print("\nFixed limits: agreement with depth-20 truth on 'loss > T', mean |loss error|, ms per judgement (desktop node), nodes per judgement -> phone ms (140 knps), stability")
print(f"{'limit':14} {'agr10 W':>8} {'agr20 W':>8} {'agr10 L':>8} {'agr20 L':>8} {'|err| W':>8} {'ms desk':>8} {'p90':>6} {'nodes':>8} {'phone ms':>9} {'p90':>6} {'unstable':>8}")
def key(f):
    k, v = f[len(S) + 3:-5].split("_"); return ({"nodes": 0, "depth": 1, "time": 2}[k], float(v))
for f in sorted(glob.glob(S + "q1_*_*.json"), key=key):
    if "truth" in f or "conv" in f: continue
    r = json.load(open(f)); n = len(r)
    ag = lambda k, T: sum((x["lite"][k] > T) == (it["truth"][k] > T) for x, it in zip(r, items)) / n
    err = st.mean(abs(x["lite"]["lw"] - it["truth"]["lw"]) for x, it in zip(r, items))
    dts = sorted(x["lite"]["dt"] * 1000 for x in r); nodes = sorted(x["lite"]["nodes"] for x in r)
    rep = [x for x in r if "again" in x]
    unst = sum((x["again"]["lw"] > .1) != (x["lite"]["lw"] > .1) or (x["again"]["lw"] > .2) != (x["lite"]["lw"] > .2) for x in rep) / max(1, len(rep))
    lab = f[len(S) + 3:-5]
    print(f"{lab:14} {ag('lw',.1):8.1%} {ag('lw',.2):8.1%} {ag('ll',.1):8.1%} {ag('ll',.2):8.1%} {err*100:7.1f}pp {st.mean(dts):8.0f} {dts[int(.9*n)]:6.0f} {st.mean(nodes):8.0f} {st.mean(nodes)/PHONE_KNPS:9.0f} {nodes[int(.9*n)]/PHONE_KNPS:6.0f} {unst:8.1%}")
try: conv = json.load(open(S + "q1_conv.json"))
except FileNotFoundError: raise SystemExit
GRID = [5000, 10000, 20000, 30000, 50000, 75000, 100000, 150000, 200000, 300000, 500000, 750000, 1000000]
def at(tr, N):
    ok = [e for e in tr if e[1] <= N]; return ok[-1] if ok else tr[0]
print("\nConvergence (lite iterations, 1M nodes per search): per move, nodes per search from which the verdict agrees with truth at every larger budget")
for k, T in [("W", .1), ("W", .2), ("L", .1), ("L", .2)]:
    firsts = []
    for c, it in zip(conv, items):
        tv = it["truth"]["lw" if k == "W" else "ll"] > T
        def loss(N):
            b = at(c["before"], N); bw = b[3] if k == "W" else lich_cp(b[5], b[4])
            if c["after"] is None: aw = c["outcome"]
            else: a = at(c["after"], N); aw = a[3] if k == "W" else lich_cp(a[5], a[4])
            return bw - aw
        agree = [(loss(N) > T) == tv for N in GRID]
        first = next((GRID[i] for i in range(len(GRID)) if all(agree[i:])), None)
        firsts.append(first)
    n = len(firsts); never = sum(f is None for f in firsts)
    cum = " ".join(f"{N//1000}k:{sum(f is not None and f <= N for f in firsts)/n:.0%}" for N in GRID)
    print(f"{k} T={T:.0%}: never within 1M {never/n:.1%} | share settled by budget -> {cum}")
