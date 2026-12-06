// Maia-3 5M value head on every position of the bench fixtures where the fixture player is to move.
// Prints JSON lines: label, game, ply, fen, maia win% (player's POV), player's result.
import { readFileSync, readdirSync } from "node:fs";
import { Chess } from "chess.js";
import { Maia3 } from "maia3-js";
const dir = process.argv[2];
const maia = new Maia3({ variant: "5m" });
await maia.load();
for (const f of readdirSync(dir).filter((f) => f.endsWith(".pgn")).sort()) {
  const label = f.replace(".pgn", "");
  const games = readFileSync(`${dir}/${f}`, "utf8").split(/\n\n(?=\[Event)/);
  for (const [gi, pgn] of games.entries()) {
    const c = new Chess();
    c.loadPgn(pgn);
    const h = c.getHeaders();
    const white = h.White === label;
    const res = h.Result === "1/2-1/2" ? 0.5 : (h.Result === "1-0") === white ? 1 : 0;
    const self = +(white ? h.WhiteElo : h.BlackElo), opp = +(white ? h.BlackElo : h.WhiteElo);
    const moves = c.history({ verbose: true }).map((m) => m.lan);
    const b = new Chess(), inputs = [], meta = [], hist = [];
    for (let ply = 0; ply < moves.length; ply++) {
      if ((ply % 2 === 0) === white) {
        inputs.push({ fen: b.fen(), priorFens: hist.slice(-7), selfElo: self, oppoElo: opp });
        meta.push({ label, game: gi, ply, fen: b.fen(), self, opp, res });
      }
      hist.push(b.fen());
      b.move(moves[ply]);
    }
    const out = await maia.predictBatch(inputs, { topK: 0 });
    out.forEach((r, i) => console.log(JSON.stringify({ ...meta[i], maia: r.winProbability, wdl: r.wdl })));
  }
}
await maia.close();
