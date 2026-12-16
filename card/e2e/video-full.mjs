// The long video, with music and no words: a new user's first run, for real. An empty Anki profile, the add-on
// installed from its file, the accounts typed in, Stockfish found, the update running until the first puzzle exists,
// and that puzzle reviewed. Everything is the add-on's own code on the real sites; the helper add-on (e2e/helper/
// kr_shots) does what a hand would do, since Wayland gives no way to move the pointer.
//
//   node e2e/video-full.mjs [--max-wait 25] [--speed 12] [--no-record]
//
// -> docs/video/full-walkthrough.mp4. It makes its own Anki folder (~/.local/share/Anki2-knightly-e2e-video, removed
// at the start of the next run) and needs the network (Lichess, Chess.com), Stockfish on PATH, and the music file
// (see docs/video/README.md). Keep the test Anki on the recorded screen, uncovered.
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { resolve } from 'node:path';
import puppeteer from 'puppeteer-core';
import * as card from './lib/card.mjs';
import { CARD_DIR, E2E_DIR, parseArgs, spawnDetached, until, wait } from './lib/common.mjs';
import { oracle } from './lib/oracle.mjs';

const args = parseArgs(process.argv.slice(2));
const BASE = resolve(homedir(), '.local/share/Anki2-knightly-e2e-video');
const PROFILE = 'Knightly Test';
const HELPER = 'http://127.0.0.1:8767';
const DEVTOOLS = 9222;
const MARKER = '.knightly-e2e';
const CACHE = resolve(homedir(), '.cache/knightly-review-video');
const MUSIC = args.music ? resolve(args.music) : CACHE + '/chess-tactician.mp3';
const DOCS = resolve(E2E_DIR, '../../docs/video');
const MAX_WAIT = Number(args['max-wait'] || 25) * 60;
const ACCOUNTS = [
  { row: 0, source: 'chesscom', name: 'gothamchess' },
  { row: 1, source: 'lichess', name: 'Crew64' },
  { row: 2, source: 'chesscom', name: 'hikaru', role: 'other' }, // another player's games: guess cards
];
const work = E2E_DIR + 'out/video/full-walkthrough';
rmSync(work, { recursive: true, force: true });
mkdirSync(work, { recursive: true });

const log = (...a) => console.log(new Date().toISOString().slice(11, 19), ...a);
const sh = (cmd, argv, opts = {}) => execFileSync(cmd, argv, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], ...opts });

async function helper(path) {
  const r = await fetch(HELPER + path, { signal: AbortSignal.timeout(60000) });
  return r.text();
}
const op = async (name, params = {}) => {
  const r = await helper('/do?' + new URLSearchParams({ op: name, ...params }));
  if (/^no |^error|unknown|failed/.test(r)) throw new Error(`helper ${name} ${JSON.stringify(params)}: ${r}`);
  return r;
};
const helperUp = () => fetch(HELPER + '/do?op=status', { signal: AbortSignal.timeout(1500) }).then(() => true, () => false);
const status = async () => JSON.parse(await op('status'));

if (!existsSync(MUSIC) && !args['no-record']) throw new Error('no music at ' + MUSIC + ' (see docs/video/README.md)');
if (await fetch('http://127.0.0.1:8765', { signal: AbortSignal.timeout(1000) }).then(() => true, () => false))
  throw new Error('your own Anki is running (its AnkiConnect answers on 8765); close it first');
if (await helperUp()) throw new Error('a test Anki is already running; stop it first');

// --- an empty profile, the add-on built from the repository, and the helper
log('building the card and the add-on');
sh('npm', ['run', 'build'], { cwd: CARD_DIR });
sh('python3', ['build.py'], { cwd: CARD_DIR + '../addon' });
const ADDON = resolve(CARD_DIR, '../addon/dist/knightly_review.ankiaddon');
if (existsSync(BASE)) {
  if (!existsSync(BASE + '/' + MARKER)) throw new Error(BASE + ' was not made by the e2e runner; not removing it');
  rmSync(BASE, { recursive: true, force: true });
}
sh('python3', [E2E_DIR + 'helper/make_profile.py', '--base', BASE, '--profile', PROFILE, '--port', '8766', '--addon', ADDON, '--addon-only']);
symlinkSync(E2E_DIR + 'helper/kr_shots', BASE + '/addons21/kr_shots');

async function startAnki() {
  // English buttons, whatever the system language
  spawnDetached('anki', ['-b', BASE, '-p', PROFILE], { QTWEBENGINE_REMOTE_DEBUGGING: '127.0.0.1:' + DEVTOOLS, LANG: 'en_US.UTF-8', LC_ALL: 'en_US.UTF-8', LANGUAGE: 'en_US' }, work + '/anki.log');
  await until(helperUp, 'the test Anki', 60000, 500);
}
await startAnki();
await op('maximize'); // fills the monitor it opened on (a new profile has no saved size)
await wait(3000);

// --- the recording
const record = !args['no-record'];
let rec;
let t0 = 0;
if (record) {
  rec = spawn('python3', [E2E_DIR + 'lib/screencast.py', work + '/screen.mp4', '--stop-file', work + '/stop'], {
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  rec.exited = new Promise(r => rec.on('exit', r));
  await new Promise((ok, fail) => {
    rec.stdout.on('data', d => String(d).includes('recording') && ok());
    rec.on('exit', c => fail(new Error('the recording stopped (' + c + ')')));
  });
  t0 = Date.now();
}
const clock = () => (record ? (Date.now() - t0) / 1000 : 0);
const fast = []; // [from, to]: sped up (the update running)

try {
  log('an empty Anki');
  await wait(4000);

  log('the install, shown and not done: the add-on is already here');
  await op('addons-open');
  await wait(3500); // the list, with Knightly Review in it
  await op('getaddons-open');
  await wait(2500);
  await op('code', { text: '208769069' });
  await wait(3500);
  await op('close', { cls: 'GetAddons' }); // no OK: it is installed already
  await wait(1200);
  await op('close', { cls: 'AddonsDialog' });
  await wait(1500);

  log('the welcome window');
  await op('welcome-open');
  await until(async () => (await status()).settings, 'the welcome window', 30000, 300);
  await wait(3500);

  log('the accounts');
  for (const a of ACCOUNTS) {
    if (a.row >= 2) {
      await op('press', { text: 'Add' }); // a new row of the table
      await wait(900);
    }
    const r = await op('account', { row: a.row, source: a.source, name: a.name, role: a.role || 'me' });
    if (r !== 'ok') throw new Error('account: ' + r);
    await wait(1200);
  }
  await wait(2000);
  await op('page', { name: 'Engine' });
  await wait(3500); // Stockfish, found by the add-on
  await op('engine', { threads: 12, hash: 4096 }); // all the cores, and 4 GB of hash
  await wait(3000);
  await op('page', { name: 'Games' });
  await wait(2000);
  await op('press', { text: 'Save' });
  await wait(2500);
  await op('press', { text: 'Yes' }); // "Settings saved. Fetch and analyse your games now?"
  const started = await until(async () => {
    const st = await status();
    return st.progress_window && st.log_lines > 0 ? st : null;
  }, 'the update to start (settings saved?)', 30000, 500);
  log('update running; accounts', started.accounts.join(', '), '· threads', started.threads, '· hash', started.hash_mb, 'MB');
  const waitFrom = clock();
  await wait(6000);

  // A card added while a review is open makes Anki start the review again, so nothing is reviewed until the whole
  // run is over: every stage idle, four looks in a row, with the cards in.
  log('waiting for the run to end (at most ' + MAX_WAIT / 60 + ' min)');
  const began = Date.now();
  let idle = 0;
  for (;;) {
    const st = await status();
    idle = !st.busy && st.notes > 0 && st.log_lines > 5 ? idle + 1 : 0;
    if (idle >= 4) break;
    if ((Date.now() - began) / 1000 > MAX_WAIT) throw new Error('the run did not end after ' + MAX_WAIT / 60 + ' minutes');
    await wait(8000);
  }
  fast.push([waitFrom + 6, clock()]);
  log('the run is over:', (await status()).notes, 'note(s)');
  await wait(2500);

  log('hiding the progress window and reviewing');
  await op('press', { text: 'Hide (keeps running)' });
  await wait(2000);
  log('guess cards put aside:', await op('bury-guess'));
  const deck = (await status()).decks.find(d => d.startsWith('Knightly Review') && !d.includes('sample'));
  if (!deck) throw new Error('no Knightly Review deck: ' + (await status()).decks);
  await op('study', { deck });
  const browser = await puppeteer.connect({ browserURL: 'http://127.0.0.1:' + DEVTOOLS, defaultViewport: null });
  const page = await until(async () => {
    for (const p of await browser.pages()) if ((await p.title().catch(() => '')) === 'main webview') return p;
    return undefined;
  }, 'the reviewer', 20000);
  await card.waitMounted(page, 'front', 30000);
  await card.setOverrides(page, { afterAnswer: 'flip', flipDelay: 800 }); // stop at the back
  await card.waitMounted(page, 'front');
  await wait(4500); // look at the position
  const { solve } = await oracle();
  const sol = solve(await card.pgnText(page), (await card.read(page)).n);
  const fenNow = () => page.evaluate(() => document.getElementById('kr-root')?.dataset.fen);
  await card.play(page, sol.line[0].uci, 'mouse');
  for (let n = 0; n < 14; n++) {
    await wait(1800);
    const s = await card.read(page).catch(() => null);
    if (s?.side === 'back') break;
    if (!s || /thinking|Loading/.test(s.status)) continue;
    if (/^✗/.test(s.status)) throw new Error('the card failed the play-out: ' + s.status);
    await card.play(page, await stockfishMove(await fenNow()), 'mouse');
  }
  await wait(7000); // the back
  browser.disconnect();
  log('done');
} finally {
  if (!args.keep) await op('quit').catch(() => undefined); // the test Anki is ours: close it, also after a failure (--keep: look at it)
  if (rec) {
    writeFileSync(work + '/stop', '');
    await rec.exited;
  }
}

function stockfishMove(fen) {
  return new Promise((ok, bad) => {
    const sf = spawn('stockfish');
    let out = '';
    const timer = setTimeout(() => (sf.kill('SIGKILL'), bad(new Error('Stockfish did not answer'))), 30000);
    sf.on('error', e => (clearTimeout(timer), bad(e)));
    sf.stdin.on('error', () => undefined);
    sf.stdout.on('data', d => {
      out += d;
      const m = /bestmove (\S+)/.exec(out);
      if (!m) return;
      clearTimeout(timer);
      sf.stdin.end('quit\n');
      ok(m[1]);
    });
    sf.stdin.write(`position fen ${fen}\ngo depth 12\n`);
  });
}

if (!record) process.exit(0);
writeFileSync(work + '/edits.json', JSON.stringify({ fast }));

// --- the editing: the restart left out, the update sped up, the music under all of it
const total = Number(sh('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', work + '/screen.mp4']).trim());
const [[f0, f1]] = fast;
const SPEED = Number(args.speed || Math.max(4, Math.min(40, (f1 - f0) / 40))); // the update in about 40 s
const parts = [
  `[0:v]trim=0:${f0},setpts=PTS-STARTPTS[a]`,
  `[0:v]trim=${f0}:${f1},setpts=(PTS-STARTPTS)/${SPEED}[b]`,
  `[0:v]trim=${f1}:${total},setpts=PTS-STARTPTS[c]`,
  '[a][b][c]concat=n=3:v=1:a=0,fps=15,crop=min(iw\\,1920):ih-40:0:0,scale=-2:min(ih\\,1080)[v]',
];
const length = f0 + (f1 - f0) / SPEED + (total - f1);
const music = `[1:a]atrim=0:${length.toFixed(1)},loudnorm=I=-27:TP=-3,afade=t=in:d=2,afade=t=out:st=${(length - 4).toFixed(1)}:d=4[m]`;
const out = `${DOCS}/full-walkthrough.mp4`;
execFileSync(
  'ffmpeg',
  [
    '-y', '-loglevel', 'error', '-i', work + '/screen.mp4', '-stream_loop', '-1', '-i', MUSIC,
    '-filter_complex', parts.join(';') + ';' + music, '-map', '[v]', '-map', '[m]',
    '-c:v', 'libx264', '-preset', 'slow', '-crf', args.crf || '27', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '96k',
    '-t', length.toFixed(1), '-movflags', '+faststart', out,
  ],
  { stdio: 'inherit' },
);
console.log(`${out}: ${(readFileSync(out).length / 1048576).toFixed(1)} MB, ${length.toFixed(0)} s (recorded ${total.toFixed(0)} s)`);
process.exit(0);
