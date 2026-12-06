"""#87 Q2: does Maia-3's value head predict human results better than Stockfish's win%? Joins Maia values with the
bench caches' Stockfish evals (White POV) per fixture position where the fixture player is to move."""
import json, math, sqlite3, os, collections
rows = [json.loads(l) for l in open("/tmp/claude-1000/s/846607022858/scratchpad/maia_values.jsonl")]
C = os.path.expanduser("~/.cache/knightly/bench-81b")
ev = {}
for lab in {r["label"] for r in rows}:
    db = sqlite3.connect(f"file:{C}/{lab}.sqlite?mode=ro", uri=True)
    for k, d in db.execute("select fen_key, data from game_evals"):
        ev[(lab, k)] = json.loads(d)
def lich(cp): return 1 / (1 + math.exp(-0.00368208 * max(-1000, min(1000, cp))))
data = []
for r in rows:
    if r["ply"] < 10: continue
    e = ev.get((r["label"], " ".join(r["fen"].split()[:4])))
    if not e or not e.get("lines"): continue
    s = e["lines"][0]; sc = s["score"]; white = r["fen"].split()[1] == "w"
    w = sc.get("wdl")
    sfw = (w[0] + w[1] / 2) / 1000 if w else None
    li = (1.0 if sc["mate"] > 0 else 0.0) if sc.get("mate") is not None else lich(sc["cp"])
    if not white: sfw = 1 - sfw if sfw is not None else None; li = 1 - li
    if sfw is None: continue
    data.append(dict(r, sf=sfw, li=li))
print("positions", len(data), "games", len({(d["label"], d["game"]) for d in data}))
order = ["bench-400","bench-850","bench-1000","bench-1500","bench-2200","bench-2400","bench-2950","bench-3450"]
def brier(k, ds): return sum((d[k] - d["res"]) ** 2 for d in ds) / len(ds)
print("\nBrier score vs the game's result (lower is better)")
print("player      n     maia   sf_wdl  lichess")
for lab in order + ["all"]:
    ds = [d for d in data if lab == "all" or d["label"] == lab]
    print(f"{lab:10} {len(ds):5}  {brier('maia',ds):.3f}  {brier('sf',ds):.3f}  {brier('li',ds):.3f}")
print("\nCalibration: predicted score bin -> actual mean result (n)")
bins = [0, .1, .2, .35, .5, .65, .8, .9, 1.01]
for k in ("maia", "sf", "li"):
    out = []
    for a, b in zip(bins, bins[1:]):
        ds = [d for d in data if a <= d[k] < b]
        out.append(f"{a:.2f}-{min(b,1):.2f}: {sum(d['res'] for d in ds)/len(ds):.2f} ({len(ds)})" if ds else f"{a:.2f}-{b:.2f}: -")
    print(k, " | ".join(out))
print("\n'Decided' by Stockfish WDL (>=90% for the player): how often the player actually wins, and Maia's view")
groups = {"low (400-1500)": order[:4], "high (2200-3450)": order[4:]}
for name, labs in groups.items():
    ds = [d for d in data if d["label"] in labs and d["sf"] >= 0.9]
    gm = {}
    for d in ds: gm.setdefault((d["label"], d["game"]), d)  # first decided position per game
    g = list(gm.values())
    print(f"{name}: positions {len(ds)}, games reaching it {len(g)}, won {sum(x['res']==1 for x in g)}, drawn {sum(x['res']==.5 for x in g)}, lost {sum(x['res']==0 for x in g)}; mean Maia at first such position {sum(x['maia'] for x in g)/len(g):.2f}")
    for a, b in [(0, .7), (.7, .8), (.8, .9), (.9, 1.01)]:
        gg = [x for x in g if a <= x["maia"] < b]
        if gg: print(f"   Maia {a:.1f}-{min(b,1):.1f}: {len(gg)} games, mean result {sum(x['res'] for x in gg)/len(gg):.2f}")
print("\nSame with Maia >= 0.9 as the signal (first such position per game)")
for name, labs in groups.items():
    gm = {}
    for d in data:
        if d["label"] in labs and d["maia"] >= 0.9: gm.setdefault((d["label"], d["game"]), d)
    g = list(gm.values())
    if g: print(f"{name}: games {len(g)}, mean result {sum(x['res'] for x in g)/len(g):.2f}, lost {sum(x['res']==0 for x in g)}, drawn {sum(x['res']==.5 for x in g)}; mean SF there {sum(x['sf'] for x in g)/len(g):.2f}")
print("\nWhere they disagree: SF >= 0.9 but Maia < 0.75 (per position)")
ds = [d for d in data if d["sf"] >= .9 and d["maia"] < .75]
print(len(ds), "positions, mean result", round(sum(d["res"] for d in ds)/max(1,len(ds)),2))
ds = [d for d in data if d["sf"] >= .9 and d["maia"] >= .9]
print("SF>=0.9 and Maia>=0.9:", len(ds), "positions, mean result", round(sum(d["res"] for d in ds)/max(1,len(ds)),2))
