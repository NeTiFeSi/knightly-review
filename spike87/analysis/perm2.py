import chess, chess.engine
eng = chess.engine.SimpleEngine.popen_uci("stockfish"); eng.configure({"Threads": 1, "Hash": 16})
start = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p3/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq - 4 4")
orders = {"A": ["a2a3", "a7a6", "f1e2", "f8e7"], "B": ["f1e2", "f8e7", "a2a3", "a7a6"], "C": ["f1e2", "a7a6", "a2a3", "f8e7"]}
def go(b, lim): return eng.analyse(b, lim, game=object())["score"].white()
try:
    for lim in [chess.engine.Limit(nodes=200000), chess.engine.Limit(depth=16)]:
        print(lim)
        for name, mv in orders.items():
            b = start.copy()
            for m in mv: b.push_uci(m)
            print(" ", name, " ".join(mv), "| halfmove", b.halfmove_clock, "->", go(b, lim), go(b, lim))
        for hm in (0, 2, 20, 60, 90):
            bb = chess.Board(b.board_fen() + f" w KQkq - {hm} 6")
            print("   same FEN, halfmove", hm, "->", go(bb, lim))
finally:
    eng.quit()
