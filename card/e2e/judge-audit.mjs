// Audit of the play-out's judge (#87): are its "the advantage slipped" failures real? Reads the engine logs that
// walkthrough.mjs records, judges every position again with a much deeper Stockfish (on PATH), and replays the
// play-out's rule over both, and over variants of lite (run in Node) and of the rule.
//
//   node e2e/judge-audit.mjs [label prefix]      (default "audit-2200-"; output: e2e/out/walkthrough/judge-audit.json)
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { availableParallelism } from 'node:os';
import { Chess } from 'chessops/chess';
import { makeFen, parseFen } from 'chessops/fen';
import { chessgroundDests } from 'chessops/compat';
import { parseUci } from 'chessops/util';
import { CARD_DIR, E2E_DIR } from './lib/common.mjs';

const DIR = E2E_DIR + 'out/walkthrough/';
const prefix = process.argv[2] || 'audit-2200-';
const DEEP = 2_000_000;
const RANGE = 0.1;
const LITE = CARD_DIR + 'node_modules/stockfish/bin/stockfish-19-lite-single.js';

/** One UCI engine: the side to move's expected score and the best move, as the card's entry.ts reads them. */
function engine(cmd, args) {
  const p = spawn(cmd, args);
  let buf = '';
  let waiting;
  p.stdout.on('data', d => {
    buf += d;
    if (waiting && waiting.re.test(buf)) {
      const { ok } = waiting;
      waiting = undefined;
      ok(buf);
    }
  });
  const send = (s, re) => {
    buf = '';
    const out = re && new Promise(ok => (waiting = { re, ok }));
    p.stdin.write(s + '\n');
    return out;
  };
  return {
    async start() {
      await send('uci', /^uciok/m);
      send('setoption name UCI_ShowWDL value true');
      await send('isready', /^readyok/m);
    },
    async newGame() {
      send('ucinewgame');
      await send('isready', /^readyok/m);
    },
    async judge(fen, nodes) {
      const out = await send(`position fen ${fen}\ngo nodes ${nodes}`, /^bestmove .*\n/m);
      const wdl = out.split('\n').filter(l => / wdl /.test(l) && !/ (lower|upper)bound/.test(l));
      const m = / wdl (\d+) (\d+) (\d+)/.exec(wdl[wdl.length - 1] || '');
      if (!m) throw new Error('no WDL for ' + fen);
      return { score: (+m[1] + +m[2] / 2) / 1000, best: /^bestmove (\S+)/m.exec(out)[1] };
    },
    quit: () => p.kill(),
  };
}

// The plays: each card's judgements, as PlayOut made them: the position after the first move, then per turn the
// position the user got (after Maia-3's reply) and the one they left (after their move).
const plays = [];
for (const file of readdirSync(DIR).filter(f => f.startsWith(prefix) && f.endsWith('.json') && !f.includes('partial'))) {
  for (const row of JSON.parse(readFileSync(DIR + file, 'utf8')).rows) {
    const judged = (row.engines || []).filter(e => !e.maia && !e.nodes);
    if (judged.length < 3) continue;
    const turns = [];
    for (let i = 1; i + 1 < judged.length; i += 2) turns.push({ got: judged[i], left: judged[i + 1] });
    plays.push({ file, card: row.card, outcome: row.outcome, status: row.status, pgn: row.pgn, first: judged[0], turns, log: judged });
  }
}

/**
 * The play-out's rule (playout.ts) over one source of scores. `ref` is what a move is held against: 'highest' (the
 * card's rule: the best so far); 'previous' (the position it was played from: one lone blunder never fails);
 * 'held' (the position played from, kept after a slip until the advantage is won back). Returns the turn that
 * failed it, or undefined.
 */
function failsAt(play, score, { range = RANGE, ref = 'highest' } = {}) {
  let best = 1 - score(play.first.fen);
  let strikes = 0;
  for (let i = 0; i < play.turns.length; i++) {
    const got = score(play.turns[i].got.fen);
    if (ref === 'highest') best = Math.max(best, got);
    else if (ref === 'previous' || !strikes) best = got;
    const now = 1 - score(play.turns[i].left.fen);
    if (best - now > range) {
      if (++strikes >= 2) return i;
    } else strikes = 0;
  }
  return undefined;
}

// Control moves: at each user position, one other legal move (the same on every run), to see which real errors a
// variant would miss.
const controls = [];
for (const p of plays)
  for (const [i, t] of p.turns.entries()) {
    const pos = Chess.fromSetup(parseFen(t.got.fen).unwrap()).unwrap();
    const moves = [...chessgroundDests(pos)].flatMap(([from, tos]) => tos.map(to => from + to));
    const move = parseUci(moves[(i * 7 + t.got.fen.length) % moves.length]);
    if (!pos.isLegal(move)) continue;
    pos.play(move);
    if (pos.isEnd()) continue;
    controls.push({ from: t.got.fen, to: makeFen(pos.toSetup()) });
  }

/** `jobs` shared out to one engine per core but two. */
async function parallel(make, jobs, run) {
  let next = 0;
  await Promise.all(
    Array.from({ length: Math.max(1, availableParallelism() - 2) }, async () => {
      const e = make();
      await e.start();
      while (next < jobs.length) await run(e, jobs[next++]);
      e.quit();
    }),
  );
}

const fens = new Set();
for (const p of plays) for (const j of p.log) fens.add(j.fen);
for (const c of controls) fens.add(c.from).add(c.to);
console.log(`${plays.length} plays, ${fens.size} positions`);

const CACHE = DIR + 'judge-audit.cache.json';
let cache = {};
try {
  cache = JSON.parse(readFileSync(CACHE, 'utf8'));
} catch (_) {}
const deepKey = 'deep ' + createHash('sha1').update([...fens].sort().join('|')).digest('hex');
const deep = new Map(Object.entries(cache[deepKey] || {}));
await parallel(() => engine('stockfish', []), [...fens].filter(f => !deep.has(f)), async (e, fen) => {
  await e.newGame(); // every position on its own
  deep.set(fen, await e.judge(fen, DEEP));
});
cache[deepKey] = Object.fromEntries(deep);
writeFileSync(CACHE, JSON.stringify(cache));

/** Lite's scores per source. `order`: in the card's order with the hash it carries over; else each on its own. */
async function lite(nodes, order) {
  // kept, so that trying another rule doesn't search everything again
  const key = `${nodes} ${order} ` + createHash('sha1').update([...fens].sort().join('|')).digest('hex');
  if (cache[key]) {
    const [own, single] = cache[key];
    return (play, fen) => (play ? own[plays.indexOf(play)]?.[fen] : undefined) ?? single[fen];
  }
  const scores = new Map();
  const make = () => engine('node', [LITE]);
  if (order)
    await parallel(make, plays, async (e, p) => {
      await e.newGame();
      const own = new Map();
      for (const j of p.log) own.set(j.fen, (await e.judge(j.fen, nodes)).score);
      scores.set(p, own);
    });
  const rest = order ? [...new Set(controls.flatMap(c => [c.from, c.to]))] : [...fens];
  const single = new Map();
  await parallel(make, rest, async (e, fen) => {
    await e.newGame();
    single.set(fen, (await e.judge(fen, nodes)).score);
  });
  cache[key] = [plays.map(p => scores.has(p) ? Object.fromEntries(scores.get(p)) : undefined), Object.fromEntries(single)];
  writeFileSync(CACHE, JSON.stringify(cache));
  return (play, fen) => (play && scores.get(play)?.get(fen)) ?? single.get(fen);
}

const logged = new Map(plays.map(p => [p, new Map(p.log.map(j => [j.fen, j.score]))]));
const sources = {
  'lite 30k, replayed in order': await lite(30000, true),
  'lite 30k, clean hash': await lite(30000, false),
  'lite 100k, clean hash': await lite(100000, false),
  'lite 100k, replayed in order': await lite(100000, true),
};

const truth = fen => deep.get(fen).score;
const failures = plays.filter(p => p.outcome === 'failed' && /slipped/.test(p.status));
const real = failures.filter(p => failsAt(p, truth) !== undefined);

// How far the node replay is from what the card saw
const diffs = plays.flatMap(p => p.log.map(j => Math.abs(j.score - sources['lite 30k, replayed in order'](p, j.fen))));

const errors = controls.filter(c => truth(c.from) - (1 - truth(c.to)) > RANGE);
const variants = [];
for (const [name, src] of [['card (logged)', (p, fen) => logged.get(p).get(fen)], ...Object.entries(sources)])
  for (const ref of ['highest', 'previous', 'held'])
    for (const range of [0.1, 0.15, 0.2]) {
      const failed = plays.filter(p => failsAt(p, f => src(p, f), { range, ref }) !== undefined);
      // a control move's one judgement, on lite's own numbers (the logged ones don't cover it)
      const caught = name === 'card (logged)' ? undefined : errors.filter(c => src(null, c.from) - (1 - src(null, c.to)) > range);
      variants.push({
        source: name,
        ref,
        range,
        failed: failed.length,
        falseFails: failed.filter(p => failsAt(p, truth, { range }) === undefined).length,
        errorsCaught: caught && `${caught.length}/${errors.length}`,
      });
    }

const out = {
  plays: plays.length,
  turns: plays.reduce((a, p) => a + p.turns.length, 0),
  slipFailures: failures.length,
  confirmedByDeep: real.length,
  replayDiff: { mean: diffs.reduce((a, b) => a + b, 0) / diffs.length, over5: diffs.filter(d => d > 0.05).length, of: diffs.length },
  variants,
  failures: failures.map(p => ({
    file: p.file,
    card: p.card,
    status: p.status,
    real: failsAt(p, truth) !== undefined,
    turns: p.turns.map(t => ({
      fen: t.got.fen,
      liteGot: t.got.score,
      deepGot: truth(t.got.fen),
      liteLeft: +(1 - t.left.score).toFixed(4),
      deepLeft: +(1 - truth(t.left.fen)).toFixed(4),
    })),
    liteBest0: 1 - p.first.score,
    deepBest0: 1 - truth(p.first.fen),
  })),
};
writeFileSync(DIR + 'judge-audit.json', JSON.stringify(out, null, 2));
console.log(JSON.stringify({ ...out, failures: undefined, variants: undefined }));
console.table(variants);
for (const f of out.failures) {
  console.log(`\n${f.file} card ${f.card} ${f.real ? 'REAL' : 'FALSE'} ${f.status.slice(0, 60)}`);
  console.log(` start  lite ${f.liteBest0.toFixed(2)} deep ${f.deepBest0.toFixed(2)}`);
  for (const t of f.turns)
    console.log(` got    lite ${t.liteGot.toFixed(2)} deep ${t.deepGot.toFixed(2)} | left lite ${t.liteLeft.toFixed(2)} deep ${t.deepLeft.toFixed(2)}`);
}
process.exit(0);
