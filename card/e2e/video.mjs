// Makes a documentation video from a storyboard in docs/video/: the narration is spoken (Piper), the actions drive the
// test Anki while the screen is recorded (through the desktop's screen-cast portal), and ffmpeg joins picture, voice
// and captions into an MP4 and a GIF preview.
//
//   node e2e/video.mjs setup                     once: Piper and its voice, in ~/.cache/knightly-review-video
//   node e2e/video.mjs <name> [--no-record]      docs/video/<name>.md -> docs/video/<name>.mp4 and .gif
//
// --no-record runs the actions and the voice without recording (a rehearsal: shows what the actions do).
// The test Anki must be running (`node e2e/run.mjs setup`), on the screen the recording shows, with nothing over it.
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { resolve } from 'node:path';
import * as card from './lib/card.mjs';
import { E2E_DIR, parseArgs, until, wait } from './lib/common.mjs';
import { AndroidTarget } from './lib/android.mjs';
import { DesktopTarget } from './lib/desktop.mjs';
import { oracle } from './lib/oracle.mjs';

const args = parseArgs(process.argv.slice(2));
const name = args._[0];
const CACHE = resolve(homedir(), '.cache/knightly-review-video');
const VOICE = args.voice || 'en_GB-alba-medium';
const BACH = CACHE + '/bach-wtc1-prelude-fugue1.ogg'; // CC0 (Musopen, on Wikimedia Commons), recorded quietly (-35 dB)
const MUSIC_DEFAULT = CACHE + '/chess-tactician.mp3'; // Pixabay: download it by hand (the site refuses programs)
const MUSIC = args.music ? resolve(args.music) : MUSIC_DEFAULT; // --music FILE [--gain X]: another track
const MUSIC_URL =
  'https://upload.wikimedia.org/wikipedia/commons/a/ac/JS_Bach_-_Well_Tempered_Clavier_-_Prelude_in_Fugue_No.1_in_C_major.ogg';
const PY = CACHE + '/venv/bin/python';
const DOCS = resolve(E2E_DIR, '../../docs/video');
const LEAD = 0.3; // seconds between "recording" and the first frame
const PAUSE = 0.6; // seconds of quiet after each narration


function sh(cmd, argv, opts = {}) {
  return execFileSync(cmd, argv, { stdio: 'inherit', ...opts });
}

if (name === 'setup') {
  mkdirSync(CACHE + '/voices', { recursive: true });
  if (!existsSync(PY)) sh('python3', ['-m', 'venv', CACHE + '/venv']);
  sh(PY, ['-m', 'pip', 'install', '-q', 'piper-tts']);
  sh(PY, ['-m', 'piper.download_voices', '--download-dir', CACHE + '/voices', VOICE]);
  if (!existsSync(BACH)) sh('curl', ['-sL', '-o', BACH, MUSIC_URL]);
  console.log('ready:', CACHE);
  process.exit(0);
}
if (!name) throw new Error('usage: video.mjs setup | video.mjs <name> [--no-record]');
if (!existsSync(PY)) throw new Error('run `node e2e/video.mjs setup` first');
if (!existsSync(MUSIC) && !args.rejoin) throw new Error('no music at ' + MUSIC + ' (see docs/video/README.md)');

// --- the storyboard: "- `action arg` — narration"
const steps = readFileSync(`${DOCS}/${name}.md`, 'utf8')
  .split('\n')
  .map(l => /^- `([^`]+)` — (.+)$/.exec(l))
  .filter(Boolean)
  .map(m => ({ action: m[1].trim(), say: m[2].trim() }));
if (!steps.length) throw new Error('no steps in docs/video/' + name + '.md');

const work = `${E2E_DIR}out/video/${name}`;
const rejoin = !!args.rejoin; // join the last recording again (other captions or quality), without recording
if (!rejoin) rmSync(work, { recursive: true, force: true });
mkdirSync(work, { recursive: true });

// --- the voice
writeFileSync(work + '/lines.json', JSON.stringify(steps.map(s => s.say)));
const durations = rejoin ? [] : JSON.parse(
  execFileSync(PY, ['-W', 'ignore', E2E_DIR + 'lib/voice.py', `${CACHE}/voices/${VOICE}.onnx`, work + '/lines.json', work], {
    encoding: 'utf8',
  })
    .trim()
    .split('\n')
    .pop(),
);

// --- the actions (desktop, the sample deck)
// the phone video is recorded on the test phone (KR_DROID_USER=999 KR_DROID_PACKAGE=com.ichi2.anki KR_ADB_SERIAL=...)
const phone = name === 'on-the-phone';
const t = phone ? new AndroidTarget() : new DesktopTarget();
if (!rejoin) await t.assertSafe();
const { solve } = await oracle();
let page = rejoin || phone ? null : await t.page(); // the phone opens its deck in the first step
const fenNow = () => page.evaluate(() => document.getElementById('kr-root')?.dataset.fen);
let sol;
let shown; // the card on screen when the answer was given: [n, fen]

/** A good move at `fen` from this machine's Stockfish. */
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

/** The test-only helper add-on (e2e/helper/kr_shots): a real add-on window, left on screen. */
async function win(op, params = {}) {
  const r = await fetch('http://127.0.0.1:8767/win?' + new URLSearchParams({ op, ...params }), { signal: AbortSignal.timeout(20000) });
  const text = await r.text();
  if (text !== 'ok') throw new Error(`helper ${op}: ${text}`);
}

const actions = {
  async 'open-settings'() {
    await t.ac('guiDeckBrowser'); // the deck list behind the window
    await wait(500);
    await win('open', { what: 'settings' });
  },
  async 'open-welcome'() {
    await t.ac('guiDeckBrowser');
    await wait(500);
    await win('open', { what: 'welcome' });
  },
  async 'open-progress'() {
    await win('open', { what: 'progress' });
  },
  async 'settings-page'(...name) {
    await win('page', { name: name.join(' ') });
  },
  async 'close-settings'() {
    await win('close');
  },
  async 'card-settings'() {
    await card.openSettings(page);
  },
  async 'open-deck'() {
    await win('close').catch(() => undefined);
    page = await t.openDeck();
    await card.waitMounted(page, 'front');
    // the defaults a new user has; on the phone the card stops at its back, so the video can look at it
    await card.setOverrides(page, phone ? { afterAnswer: 'flip', flipDelay: 800, intro: 'lastMove' } : null);
    await card.waitMounted(page, 'front');
    sol = solve(await card.pgnText(page), (await card.read(page)).n);
  },
  async look() {},
  async hint() {
    await card.click(page, '.kr-hint');
    await card.waitStatus(page, /💡/);
  },
  async 'wrong-move'() {
    shown = [(await card.read(page)).n, await fenNow()];
    await card.play(page, sol.rejected.uci, t.pointer);
    await card.waitStatus(page, /[✓✗] /, 30000);
  },
  async 'next-card'() {
    page = await until(async () => {
      const p = await t.page().catch(() => null);
      if (!p) return null;
      const s = await card.read(p).catch(() => null);
      return s?.mounted && s.side === 'front' && (s.n !== shown[0] || (await p.evaluate(() => document.getElementById('kr-root')?.dataset.fen)) !== shown[1]) ? p : null;
    }, 'the next card', 30000, 300);
    // from here on the card stops at its back, so the video can look at it
    await card.setOverrides(page, { afterAnswer: 'flip', flipDelay: 800 });
    await card.waitMounted(page, 'front');
    sol = solve(await card.pgnText(page), (await card.read(page)).n);
  },
  async solve() {
    // the note's best move first, then the play-out with this machine's Stockfish, until the card ends
    await card.play(page, sol.line[0].uci, t.pointer);
    for (let n = 0; n < 12; n++) {
      await wait(1500);
      const s = await card.read(page).catch(() => null);
      if (s?.side === 'back') return;
      if (!s || /thinking|Loading/.test(s.status)) continue;
      if (/^✗/.test(s.status)) throw new Error('the card failed the play-out: ' + s.status);
      await card.play(page, await stockfishMove(await fenNow()), t.pointer);
    }
  },
  async stats() {
    // the stats sit under the board: scroll them into view
    const shown = await page.evaluate(() => {
      const el = [...document.querySelectorAll('.kr-stats')].find(e => !e.hidden && e.offsetParent);
      if (!el) return false;
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      return true;
    });
    if (!shown) throw new Error('no stats on the back of this card');
  },
  async back() {
    await until(async () => {
      const p = await t.page().catch(() => null);
      const s = p && (await card.read(p).catch(() => null));
      if (s?.mounted && s.side === 'back') {
        page = p;
        return true;
      }
      return null;
    }, 'the back of the card', 30000, 300);
  },
};

// --- the recording
const record = !args['no-record'] && !rejoin;
let rec;
let recStart = 0;
if (record) {
  const stop = work + '/stop';
  if (phone) {
    // the phone's own recorder (at most 180 s); stopped with SIGINT so the file is finished
    t.shell('rm -f /sdcard/kr-video.mp4');
    rec = spawn('adb', ['-s', t.serial, 'shell', 'screenrecord', '--bit-rate', '6000000', '--time-limit', '170', '/sdcard/kr-video.mp4'], {
      stdio: 'ignore',
    });
    rec.exited = new Promise(r => rec.on('exit', r));
    await wait(1500);
  } else {
    rec = spawn('python3', [E2E_DIR + 'lib/screencast.py', work + '/screen.mp4', '--stop-file', stop], {
      stdio: ['ignore', 'pipe', 'inherit'],
    });
    rec.exited = new Promise(r => rec.on('exit', r));
    await new Promise((ok, fail) => {
      rec.stdout.on('data', d => String(d).includes('recording') && ok());
      rec.on('exit', c => fail(new Error('the recording stopped (' + c + ')')));
    });
  }
  recStart = Date.now();
  await wait(LEAD * 1000);
}

// --- the run: each step's action goes with its narration
const clock = () => (record ? (Date.now() - recStart) / 1000 : 0);
let timeline = [];
try {
  if (rejoin) throw 'rejoin';
  for (const [i, s] of steps.entries()) {
    const [fn, ...rest] = s.action.split(' ');
    if (!actions[fn]) throw new Error('no action "' + fn + '"');
    const at = clock();
    console.log(`${at.toFixed(1)}s ${s.action}: ${s.say}`);
    await Promise.all([actions[fn](...rest), wait((durations[i] + PAUSE) * 1000)]);
    timeline.push({ at, end: at + durations[i], i });
  }
  await wait(1500);
} catch (e) {
  if (e !== 'rejoin') throw e;
} finally {
  if (rec) {
    if (phone) {
      t.shell('pkill -2 screenrecord || true'); // other users' processes answer "not permitted"
      await rec.exited;
      await wait(1500);
      t.adb('pull', '/sdcard/kr-video.mp4', work + '/screen.mp4');
      t.shell('rm -f /sdcard/kr-video.mp4');
    } else {
      writeFileSync(work + '/stop', '');
      await rec.exited;
    }
  }
}
if (rejoin) timeline = JSON.parse(readFileSync(work + '/timeline.json', 'utf8'));
else if (record) writeFileSync(work + '/timeline.json', JSON.stringify(timeline));
if (!record && !rejoin) process.exit(0);

// --- the joining: voice at each step's start, captions from the same times
const stamp = s => {
  const ms = Math.round(s * 1000);
  const p = (n, w = 2) => String(n).padStart(w, '0');
  return `${p(Math.floor(ms / 3600000))}:${p(Math.floor(ms / 60000) % 60)}:${p(Math.floor(ms / 1000) % 60)},${p(ms % 1000, 3)}`;
};
writeFileSync(
  work + '/captions.srt',
  timeline.map((x, n) => `${n + 1}\n${stamp(x.at)} --> ${stamp(x.end)}\n${steps[x.i].action === 'stats' ? '{\\an8}' : ''}${steps[x.i].say}\n`).join('\n'),
);
const inputs = timeline.flatMap(x => ['-i', `${work}/${x.i}.wav`]);
const delays = timeline.map((x, n) => `[${n + 1}:a]adelay=${Math.round(x.at * 1000)}:all=1[a${n}]`);
const total = timeline.at(-1).end + 2;
const music = `[${timeline.length + 1}:a]highpass=f=120,equalizer=f=1000:t=o:w=2:g=-9,equalizer=f=3000:t=o:w=1.5:g=-6,volume=${args.gain || (MUSIC === BACH ? 1.2 : 0.2)},afade=t=in:d=2,afade=t=out:st=${(total - 3).toFixed(1)}:d=3[bg]`;
// the voice is levelled (voices differ in loudness). The music keeps one level the whole time, with a dip in the
// speech range (and no low rumble) so the voice has room to be understood
const mix =
  timeline.map((_, n) => `[a${n}]`).join('') +
  `amix=inputs=${timeline.length}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=7[v];${music};` +
  '[v][bg]amix=inputs=2:normalize=0:duration=longest[mixed]';
const mp4 = `${DOCS}/${name}.mp4`;
const style = `FontName=DejaVu Sans,FontSize=${phone ? 7 : 11},Outline=1,Shadow=0,MarginV=22,PrimaryColour=&H00FFFFFF&,OutlineColour=&H00202020&`;
sh('ffmpeg', [
  '-y', '-loglevel', 'error', '-i', work + '/screen.mp4', ...inputs, '-stream_loop', '-1', '-i', MUSIC,
  '-filter_complex', `${delays.join(';')};${mix}`,
  '-vf', `${phone ? 'fps=15,scale=-2:min(ih\\,1280)' : 'crop=iw:ih-40:0:0'},subtitles=${work}/captions.srt:force_style='${style}'`,
  '-map', '0:v', '-map', '[mixed]', '-c:v', 'libx264', '-preset', 'slow', '-crf', args.crf || '27', '-pix_fmt', 'yuv420p',
  '-c:a', 'aac', '-b:a', '96k', '-t', total.toFixed(1), '-movflags', '+faststart', mp4,
]);
// the preview: the first seconds, small
sh('ffmpeg', [
  '-y', '-loglevel', 'error', '-t', '8', '-i', mp4, '-vf',
  `fps=8,scale=${phone ? 300 : 720}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer`,
  `${DOCS}/${name}.gif`,
]);
const size = f => (readFileSync(f).length / 1048576).toFixed(1) + ' MB';
console.log(`${mp4}: ${size(mp4)}, ${timeline.at(-1).end.toFixed(0)} s; preview ${size(`${DOCS}/${name}.gif`)}`);
process.exit(0); // the DevTools connection would keep Node alive
