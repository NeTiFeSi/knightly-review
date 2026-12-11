// Target: Anki desktop, in a base folder of its own made for each run, driven through AnkiConnect + DevTools.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, resolve } from 'node:path';
import { E2E_DIR, MODEL, puppeteer, SAMPLE_DECK, spawnDetached, until, wait } from './common.mjs';

const env = process.env;
export const DESKTOP = {
  /** Made for each run (helper/make_profile.py) and removed after a clean one. */
  base: resolve(env.KR_ANKI_BASE || homedir() + '/.local/share/Anki2-knightly-e2e'),
  profile: env.KR_ANKI_PROFILE || 'Knightly Test',
  port: Number(env.KR_ANKI_PORT || 8766),
  devtools: Number(env.KR_DEVTOOLS_PORT || 9222),
  /** Your own Anki's AnkiConnect; only used to detect that it is running. */
  userPort: Number(env.KR_USER_ANKI_PORT || 8765),
  /** Python with Anki's `aqt` package, for helper/make_profile.py. */
  python: env.KR_ANKI_PYTHON || 'python3',
  log: E2E_DIR + 'out/anki-desktop.log',
};

/** The file make_profile.py leaves in the folders it makes: only those are ever removed. */
const MARKER = '.knightly-e2e';

export async function ankiConnect(port, action, params = {}, timeout = 15000) {
  const r = await fetch('http://127.0.0.1:' + port, {
    method: 'POST',
    body: JSON.stringify({ action, version: 6, params }),
    signal: AbortSignal.timeout(timeout),
  });
  const j = await r.json();
  if (j.error) throw new Error(action + ': ' + j.error);
  return j.result;
}

async function responds(port) {
  try {
    await ankiConnect(port, 'version', {}, 1500);
    return true;
  } catch (_) {
    return false;
  }
}

export class DesktopTarget {
  name = 'desktop';
  pointer = 'mouse';

  ac(action, params) {
    return ankiConnect(DESKTOP.port, action, params);
  }

  /** Refuse to touch anything but the test profile. */
  async assertSafe() {
    if (DESKTOP.port === DESKTOP.userPort) throw new Error('KR_ANKI_PORT must not be your own AnkiConnect port');
    const p = await this.ac('getActiveProfile');
    if (p !== DESKTOP.profile) throw new Error(`active profile is "${p}", expected "${DESKTOP.profile}"; refusing`);
  }

  async running() {
    return responds(DESKTOP.port);
  }

  /** The test profile's base folder exists (made by an earlier run, or by something else). */
  exists() {
    return existsSync(DESKTOP.base);
  }

  /** Make the test profile: a new base folder with AnkiConnect and the add-on at `addon` (.ankiaddon). */
  create(addon) {
    if (this.exists()) throw new Error(DESKTOP.base + ' exists already');
    const out = execFileSync(
      DESKTOP.python,
      [E2E_DIR + 'helper/make_profile.py', '--base', DESKTOP.base, '--profile', DESKTOP.profile, '--port', String(DESKTOP.port), '--addon', addon,
        ...(process.env.KR_WELCOME ? ['--welcome'] : [])], // KR_WELCOME=1: the welcome window opens at the first start
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] },
    );
    return JSON.parse(out.trim().split('\n').pop());
  }

  /** Remove the test profile's base folder: only one the runner made, and only with its Anki closed. */
  async remove() {
    if (!this.exists()) return 'nothing to remove';
    if (await this.running()) throw new Error('the test Anki is running; stop it first');
    if (!existsSync(DESKTOP.base + '/' + MARKER))
      throw new Error(DESKTOP.base + ' was not made by the e2e runner (no ' + MARKER + '); not removing it');
    rmSync(DESKTOP.base, { recursive: true, force: true });
    return 'removed ' + DESKTOP.base;
  }

  /** Python tracebacks the test Anki wrote to its log during this run. */
  logProblems() {
    let text = '';
    try {
      text = readFileSync(DESKTOP.log, 'utf8');
    } catch (_) {
      return [];
    }
    const lines = text.split('\n');
    const out = [];
    lines.forEach((l, i) => {
      if (l.startsWith('Traceback')) {
        const end = lines.findIndex((x, j) => j > i && x && !x.startsWith(' ') && !x.startsWith('Traceback'));
        out.push(lines.slice(i, end < 0 ? i + 12 : end + 1).join('\n'));
      }
    });
    return out;
  }

  /** Start the test Anki (only one Anki can run at a time). `freshLog`: start its log anew. */
  async start({ closeUserAnki = false, freshLog = false } = {}) {
    if (await this.running()) return 'already running';
    if (!this.exists()) throw new Error('no test profile at ' + DESKTOP.base + ' (node e2e/run.mjs setup, or test)');
    if (freshLog) {
      mkdirSync(dirname(DESKTOP.log), { recursive: true });
      writeFileSync(DESKTOP.log, '');
    }
    if (await responds(DESKTOP.userPort)) {
      if (!closeUserAnki)
        throw new Error('your own Anki is running; close it first (or pass --close-user-anki to close it cleanly)');
      await ankiConnect(DESKTOP.userPort, 'guiExitAnki');
      await until(async () => !(await responds(DESKTOP.userPort)), 'your Anki to close', 30000);
      await wait(1500);
    }
    spawnDetached(
      'anki',
      ['-b', DESKTOP.base, '-p', DESKTOP.profile],
      { QTWEBENGINE_REMOTE_DEBUGGING: '127.0.0.1:' + DESKTOP.devtools },
      DESKTOP.log,
    );
    await until(() => this.running(), 'the test Anki to start', 60000, 500);
    await this.assertSafe();
    return 'started';
  }

  async stop() {
    if (!(await this.running())) return 'not running';
    await this.assertSafe();
    await this.ac('guiExitAnki');
    await until(async () => !(await this.running()), 'the test Anki to close', 30000);
    return 'stopped';
  }

  async connect() {
    this.browser = await puppeteer.connect({ browserURL: 'http://127.0.0.1:' + DESKTOP.devtools, defaultViewport: null });
  }

  disconnect() {
    if (this.browser) this.browser.disconnect();
    this.browser = undefined;
  }

  /** The reviewer webview. Waited for: while Anki reloads it (a new card, a flip) its title is briefly not set. */
  async page() {
    if (!this.browser) await this.connect();
    return until(async () => {
      for (const p of await this.browser.pages()) if ((await p.title().catch(() => '')) === 'main webview') return p;
      return undefined;
    }, 'the reviewer webview', 5000);
  }

  /** Show the front of a sample-deck card. */
  async openDeck() {
    await this.ac('guiDeckOverview', { name: SAMPLE_DECK });
    await wait(300);
    if (!(await this.ac('guiDeckReview', { name: SAMPLE_DECK }))) throw new Error('could not open ' + SAMPLE_DECK);
    await until(async () => {
      const c = await this.ac('guiCurrentCard');
      return c && c.deckName === SAMPLE_DECK;
    }, 'a card from ' + SAMPLE_DECK);
    return this.page();
  }

  /** Identity of the card on screen. */
  async currentCard() {
    const c = await this.ac('guiCurrentCard');
    if (!c || c.deckName !== SAMPLE_DECK) throw new Error('the card on screen is not from ' + SAMPLE_DECK);
    return { id: c.cardId, deck: c.deckName };
  }

  async templateConfig() {
    const t = await this.ac('modelTemplates', { modelName: MODEL });
    return Object.values(t).map(x => (x.Front.match(/window\.KR_CONFIG\s*=\s*\{[^{}]*\}/) || [''])[0]);
  }

  async screenshot(page, file) {
    await page.screenshot({ path: file });
  }
}
