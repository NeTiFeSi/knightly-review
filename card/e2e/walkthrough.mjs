// The persona walkthrough (#91): review one deck the way a player does, and record what happens per card: the time
// from the card shown to its result, the moves played, the outcome, and a screenshot.
//
//   node e2e/walkthrough.mjs "<deck name>" <persona label> [max cards] [--target desktop|android]
//
// Desktop: the test profile that `node e2e/run.mjs setup` makes. Android: the test app (KR_DROID_* as for run.mjs).
// Each card is played with the note's own solution (the oracle), as a player who knows the line would. In a play-out
// (#87) the replies come from Maia, not from the note, so the moves there are Stockfish's (on PATH). The result is read
// from the card's screen. Output: e2e/out/walkthrough/<label>.json and <label>.md.
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, writeFileSync } from 'node:fs';
import { AndroidTarget } from './lib/android.mjs';
import { DesktopTarget } from './lib/desktop.mjs';
import * as card from './lib/card.mjs';
import { oracle } from './lib/oracle.mjs';
import { E2E_DIR, parseArgs, until, wait } from './lib/common.mjs';

const args = parseArgs(process.argv.slice(2));
const [deck, label = 'persona', maxArg] = args._;
if (!deck) throw new Error('usage: walkthrough.mjs "<deck name>" <label> [max cards] [--target android]');
const max = Number(maxArg || 50);
const out = E2E_DIR + 'out/walkthrough/';
mkdirSync(out, { recursive: true });

const android = args.target === 'android';
const t = android ? new AndroidTarget(args.device) : new DesktopTarget();
await t.assertSafe();
const { solve } = await oracle();

if (android) await t.openDeck(deck);
else {
  await t.ac('guiDeckOverview', { name: deck });
  await wait(300);
  if (!(await t.ac('guiDeckReview', { name: deck }))) throw new Error('could not open ' + deck);
}

const fen = page => page.evaluate(() => document.getElementById('kr-root')?.dataset.fen);

const engine = spawn('stockfish');
let heard = '';
engine.stdout.on('data', d => (heard += d));
async function bestMove(position) {
  heard = '';
  engine.stdin.write(`position fen ${position}\ngo movetime 300\n`);
  return until(() => (heard.match(/^bestmove (\S+)/m) || [])[1], 'Stockfish', 10000, 50);
}

/** What is on screen, or null while the card is being swapped. `key` is the same on both sides of one card. */
async function screen() {
  try {
    const page = await t.page();
    const s = await card.read(page);
    if (!s.mounted) return null;
    return { page, ...s, key: s.n + ' ' + (await card.pgnText(page)) };
  } catch (_) {
    return null;
  }
}

/** Looks at the screen all the time: auto-grade leaves a result up for only a couple of seconds. */
function watch(key) {
  const w = { result: '', resultAt: 0, gone: false, stopped: false };
  w.done = (async () => {
    while (!w.stopped && !w.gone) {
      const s = await screen();
      if (s && s.key !== key) w.gone = true;
      else if (s && !w.result && /^(✗|✓(?! Good — now))/.test(s.status)) {
        w.result = s.status;
        w.resultAt = Date.now();
      }
      await wait(150);
    }
  })();
  return w;
}

/**
 * Record what the card's engines answer (lite's judgements and Maia-3's moves, in order) in window.__krLog, by
 * wrapping them as the card's script sets window.KRPlayout: a play-out can't be repeated (Maia-3 draws its moves).
 */
function logEngines(page) {
  return page.evaluate(() => {
    if (window.__krLog) return;
    window.__krLog = [];
    const wrap = api => ({
      create: async () => {
        const e = await api.create();
        const { judgeBest, maia } = e;
        e.judgeBest = async (fen, nodes) => {
          const t = Date.now();
          const r = await judgeBest(fen, nodes);
          // `nodes`: the second look before a play-out fails
          window.__krLog.push({ fen, score: r.score, best: r.best, nodes, ms: Date.now() - t });
          return r;
        };
        e.maia = async (fen, ...rest) => {
          const r = await maia(fen, ...rest);
          window.__krLog.push({ fen, maia: r.uci, win: r.win });
          return r;
        };
        return e;
      },
    });
    let api = window.KRPlayout && wrap(window.KRPlayout);
    window.__krEngines = undefined; // engines a card loaded before this aren't wrapped
    Object.defineProperty(window, 'KRPlayout', { configurable: true, get: () => api, set: v => (api = wrap(v)) });
  });
}

const rows = [];
let previous = '';
for (let i = 1; i <= max; i++) {
  const first = await until(async () => {
    const s = await screen();
    return s && s.side === 'front' && s.key !== previous ? s : null;
  }, 'the next card', 20000).catch(() => null);
  if (!first) break; // the deck is finished
  previous = first.key;
  const { page } = first;
  // `id` tells a card seen again (learning steps) from a new one
  const id = createHash('sha1').update(first.key).digest('hex').slice(0, 8);
  const row = { card: i, id, shownAt: Date.now(), status0: first.status };
  const w = watch(first.key);
  try {
    await wait(600); // the card opens one move back and animates the opponent's last move
    if (i === 1) await t.screenshot(page, out + label + '-1-front.png');
    await logEngines(page);
    await page.evaluate(() => (window.__krLog.length = 0));
    row.pgn = await card.pgnText(page);
    row.n = first.n;
    const sol = await solve(row.pgn, first.n);
    row.trace = [];
    row.moves = 0;
    row.playoutMoves = 0;
    const me = (await fen(page)).split(' ')[1];
    let before = '';
    while (!w.result && !w.gone && row.moves < 30) {
      // the player's turn: the card's intro and the opponent's reply are over
      const turn = await until(async () => {
        if (w.result || w.gone) return 'over';
        const s = await card.read(page);
        const now = await fen(page);
        const busy = /Replaying|Loading|thinking|Judging/.test(s.status);
        return !busy && now !== before && now.split(' ')[1] === me && { now, status: s.status };
      }, "the player's turn", 60000, 200);
      if (turn === 'over') break;
      const playout = await page.evaluate(() => !!document.getElementById('kr-root')?.dataset.playout);
      const uci = playout ? await bestMove(turn.now) : sol.line[row.moves]?.uci;
      if (!uci) break; // the note's line is over: the result is on its way
      before = turn.now;
      await card.play(page, uci, t.pointer);
      // a press that didn't move anything is a broken run (someone else on the board, or a bad press), not a failed card
      // AnkiDroid's old study screen reloads the page for the next card: a read can then fail, which is not a move yet
      await until(
        async () => {
          if (w.result || w.gone) return true;
          const now = await fen(page).catch(() => undefined);
          return !!now && now !== before;
        },
        'move ' + uci + ' to register',
        15000,
      );
      row.moves++;
      if (playout) row.playoutMoves++;
      row.trace.push(uci);
    }
    await until(() => w.result || w.gone, 'the result', 60000).catch(() => null);
    if (!w.result) throw new Error('no result seen on screen');
    row.status = w.result.slice(0, 120);
    row.outcome = w.result.startsWith('✓') ? 'solved' : 'failed';
    row.secs = (w.resultAt - row.shownAt) / 1000;
    row.engines = await page.evaluate(() => window.__krLog).catch(() => []);
    if (i === 1) await t.screenshot(await t.page(), out + label + '-1-answered.png').catch(() => {});
    await until(() => w.gone, 'the next card', 8000).catch(async () => {
      // AnkiDroid's new study screen: the card cannot grade itself, so press Again/Good as a person would
      if (android && t.studyScreen() === 'new') await t.gradeNative(row.outcome === 'solved' ? 3 : 1);
    });
  } catch (e) {
    row.error = e.message;
    await t.page().then(p => t.screenshot(p, out + label + '-error.png')).catch(() => {});
  }
  w.stopped = true;
  await w.done;
  rows.push(row);
  writeFileSync(out + label + '.partial.json', JSON.stringify(rows, null, 2)); // kept as it goes, in case the run stops
  if (row.error) break; // the card is still on screen in an unknown state
}

const ok = rows.filter(r => r.outcome === 'solved');
const secs = ok.map(r => r.secs).sort((a, b) => a - b);
const summary = {
  label,
  deck,
  target: t.name,
  cards: rows.length,
  distinct: new Set(rows.map(r => r.id)).size,
  solved: ok.length,
  errors: rows.filter(r => r.error).length,
  medianSecs: secs.length ? secs[Math.floor(secs.length / 2)] : null,
  movesPerCard: rows.length ? rows.reduce((a, r) => a + (r.moves || 0), 0) / rows.length : null,
};
writeFileSync(out + label + '.json', JSON.stringify({ summary, rows }, null, 2));
const md = [
  `# Walkthrough: ${label} (${deck}, ${t.name})`,
  '',
  `Cards ${summary.cards}, solved ${summary.solved}, errors ${summary.errors}. Median time per solved card: ${summary.medianSecs?.toFixed(1)} s (scripted pauses included, not a person's time). Moves per card: ${summary.movesPerCard?.toFixed(1)}.`,
  '',
  '| # | outcome | moves | seconds | note |',
  '|---|---|---|---|---|',
  ...rows.map(r => `| ${r.card} | ${r.outcome || '-'} | ${r.moves ?? '-'} | ${r.secs ? r.secs.toFixed(1) : '-'} | ${r.error || r.status.replace(/\|/g, '/').slice(0, 60)} |`),
  '',
].join('\n');
writeFileSync(out + label + '.md', md);
console.log(md.split('\n').slice(0, 3).join('\n'));
engine.kill();
process.exit(0);
