#!/usr/bin/env node
// Knightly Review end-to-end runner for real Anki (desktop) and AnkiDroid (phone).
//
//   node e2e/run.mjs [test] [--target desktop|android|both] [--only a,b] [--device ip:port] [--remove-existing]
//   node e2e/run.mjs setup [--remove-existing]     make the desktop test profile and start it (no tests)
//   node e2e/run.mjs clean                         close the desktop test Anki and remove its profile
//   node e2e/run.mjs start [--close-user-anki]     start the desktop test Anki on the existing test profile
//   node e2e/run.mjs stop                          close it
//   node e2e/run.mjs deploy --target desktop|android   push dist/ into the test profile / test app
//   node e2e/run.mjs deploy --target user [--yes]  push dist/ into YOUR Anki (dry run without --yes)
//   node e2e/run.mjs import --target android       import dist/knightly-sample.apkg into the test app (after npm run apkg)
//   node e2e/run.mjs import --target desktop       the same into the desktop test profile, through AnkiConnect
//   node e2e/run.mjs status [--target ...]         is everything reachable? what card is on screen?
//   node e2e/run.mjs reset --target desktop        make every sample card new again
//   node e2e/run.mjs list                          list scenarios
//   node e2e/run.mjs locks                         who holds the test Anki, the test phone, Stockfish
//   node e2e/run.mjs release [--target ...]        give back this worktree's lease (stop releases desktop)
//
// Every command that drives the test Anki or the test phone takes (or renews) that resource's lease for this
// worktree first, and refuses while another worktree holds it (lib/locks.mjs).
//
// A desktop test run always starts from nothing: it takes the lease, makes a new test profile (its own base folder,
// lib/desktop.mjs DESKTOP.base) with AnkiConnect and the add-on being tested (helper/make_profile.py), imports the
// sample deck, runs the scenarios, then closes Anki and gives the lease back. After a clean run (every scenario
// passed and Anki logged no error) the profile is removed; otherwise it is kept for a look, and `clean` removes it.
// A test profile left from an earlier run stops `test` and `setup` until it is dealt with: --remove-existing
// removes it first.
import * as card from './lib/card.mjs';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { CARD_DIR, Fail, outDir, parseArgs, SAMPLE_DECK } from './lib/common.mjs';
import { AndroidTarget } from './lib/android.mjs';
import { deploy } from './lib/deploy.mjs';
import { DESKTOP, DesktopTarget } from './lib/desktop.mjs';
import * as locks from './lib/locks.mjs';
import { oracle } from './lib/oracle.mjs';
import { scenarios } from './scenarios.mjs';

const args = parseArgs(process.argv.slice(2));
const cmd = args._[0] || 'test';

const LEASE = { desktop: 'anki-test', android: 'ankidroid' };

/** Take (or renew) the lease of `target` (desktop | android) for this worktree. */
function hold(target) {
  locks.acquire(LEASE[target], { command: [cmd, ...process.argv.slice(3)].join(' ') });
}

function targetNames() {
  const which = args.target || 'desktop';
  return which === 'both' ? ['desktop', 'android'] : [which];
}

function targets() {
  return targetNames().map(n => {
    if (n === 'desktop') return new DesktopTarget();
    if (n === 'android') return new AndroidTarget(args.device);
    throw new Error('unknown target ' + n + ' (desktop | android | both)');
  });
}

async function runScenarios(t) {
  const only = args.only ? String(args.only).split(',') : null;
  const list = scenarios.filter(s => (!s.targets || s.targets.includes(t.name)) && (!only || only.includes(s.name)));
  const dir = outDir(t.name);
  const { solve } = await oracle();
  await t.assertSafe();
  const results = [];
  let errorsInARow = 0;
  for (const s of list) {
    if (errorsInARow >= 2) {
      results.push({ target: t.name, scenario: s.name, status: 'SKIP', secs: '0', note: 'stopped after 2 errors in a row' });
      console.log(`SKIP  ${t.name.padEnd(8)} ${s.name.padEnd(18)}     -   stopped after 2 errors in a row`);
      continue;
    }
    const ctx = {
      attached: new WeakSet(),
      attach(page) {
        if (this.attached.has(page)) return;
        this.attached.add(page);
        ctx.logs.push(card.errorLog(page));
      },
      logs: [],
      async shot(name) {
        try {
          await t.screenshot(await t.page(), dir + s.name + '-' + name + '.png');
        } catch (_) {
          /* screenshots are best-effort */
        }
      },
      async solution(page) {
        const st = await card.read(page);
        return solve(await card.pgnText(page), st.n);
      },
    };
    const started = Date.now();
    let status = 'PASS';
    let note = '';
    try {
      const r = await s.run(t, ctx);
      if (typeof r === 'string' && r.startsWith('skipped')) {
        status = 'SKIP';
        note = r;
      } else if (typeof r === 'string') note = r;
      const pageErrors = ctx.logs.flat();
      if (pageErrors.length) throw new Fail('page errors: ' + pageErrors.join(' / '));
    } catch (e) {
      status = e instanceof Fail ? 'FAIL' : 'ERROR';
      note = e.message;
      await ctx.shot('failure');
    }
    // Leave the device without test settings.
    try {
      await card.clearOverrides(await t.page());
    } catch (_) {}
    errorsInARow = status === 'ERROR' ? errorsInARow + 1 : 0;
    const secs = ((Date.now() - started) / 1000).toFixed(1);
    results.push({ target: t.name, scenario: s.name, status, secs, note });
    console.log(`${status.padEnd(5)} ${t.name.padEnd(8)} ${s.name.padEnd(18)} ${secs.padStart(5)}s  ${note}`);
  }
  t.disconnect();
  return results;
}

/** Import dist/knightly-sample.apkg into the running test Anki, through AnkiConnect after the profile check. */
async function importSample(t) {
  await t.assertSafe();
  const file = CARD_DIR + 'dist/knightly-sample.apkg';
  readFileSync(file); // fails early if not built (npm run apkg)
  if (!(await t.ac('importPackage', { path: file }))) throw new Error('the test Anki did not import ' + file);
  const ids = await t.ac('findCards', { query: `deck:"${SAMPLE_DECK}"` });
  if (!ids.length) throw new Error('no cards in ' + SAMPLE_DECK + ' after the import');
  return `imported ${ids.length} cards into ${SAMPLE_DECK}`;
}

/** Build what a run installs: the card (dist/), the sample deck (.apkg) and the add-on (.ankiaddon). */
function build() {
  const run = (cmd, argv, cwd) => {
    try {
      execFileSync(cmd, argv, { cwd, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] });
    } catch (e) {
      throw new Error(`${cmd} ${argv.join(' ')} failed:\n${e.stdout || ''}${e.stderr || ''}`);
    }
  };
  run('npm', ['run', 'build'], CARD_DIR);
  run(DESKTOP.python, ['tools/make_sample_apkg.py'], CARD_DIR);
  run(DESKTOP.python, ['build.py'], CARD_DIR + '../addon');
  return CARD_DIR + '../addon/dist/knightly_review.ankiaddon';
}

/** Stop when a test profile is left from an earlier run, unless --remove-existing says to remove it. Returns false to
 * stop. */
async function noLeftover(t) {
  const running = await t.running();
  if (!t.exists() && !running) return true;
  if (!args['remove-existing']) {
    console.log(
      `A desktop test profile already exists: ${DESKTOP.base}${running ? ' (and its Anki is running)' : ''}.\n` +
        'It may hold the problems of an earlier run. Look at it first, then either remove it and go on\n' +
        '(rerun with --remove-existing) or postpone the tests.',
    );
    return false;
  }
  if (running) console.log('test Anki:', await t.stop());
  console.log(await t.remove());
  return true;
}

/** Make the test profile, start it and put the sample deck and the card build in it. */
async function setupDesktop(t) {
  const addon = build();
  const made = t.create(addon);
  console.log('test profile:', made.base, '- add-ons', made.addons.join(', '));
  console.log('test Anki:', await t.start({ closeUserAnki: !!args['close-user-anki'], freshLog: true }));
  console.log(await importSample(t));
  const changes = await deploy(DESKTOP.port, { apply: true });
  if (changes.length) console.log('card build:\n  - ' + changes.join('\n  - '));
}

/** After a run: close Anki and give the lease back; remove the profile only when nothing went wrong. */
async function finishDesktop(t, results) {
  const problems = results.filter(r => r.status !== 'PASS').map(r => `${r.scenario}: ${r.status} ${r.note || ''}`.trim());
  problems.push(...t.logProblems().map(tb => 'Anki logged an error:\n' + tb));
  try {
    console.log('test Anki:', await t.stop());
  } catch (e) {
    problems.push('could not close the test Anki: ' + e.message);
  }
  if (problems.length) {
    console.log(`\nKept the test profile for a look: ${DESKTOP.base} (log: ${DESKTOP.log})`);
    console.log('Remove it with `node e2e/run.mjs clean` once the problems are known.');
  } else {
    console.log(await t.remove());
  }
  console.log('lease:', locks.release(LEASE.desktop));
  return problems;
}

async function main() {
  if (cmd === 'list') {
    for (const s of scenarios) console.log(`${s.name.padEnd(18)} ${(s.targets || ['desktop', 'android']).join('+').padEnd(16)} ${s.about}`);
    return 0;
  }
  if (cmd === 'locks') {
    const all = locks.list();
    if (!all.length) console.log('nothing is locked (' + locks.lockDir() + ')');
    for (const l of all) {
      const until = l.expires ? ', until ' + new Date(l.expires).toLocaleTimeString() : '';
      console.log(`${l.name.padEnd(10)} ${l.state.padEnd(8)} ${l.owner || l.cwd || ''} (pid ${l.pid}${until}) ${l.command || ''}`);
    }
    return 0;
  }
  if (cmd === 'release') {
    for (const n of targetNames()) console.log(n + ':', locks.release(LEASE[n]));
    return 0;
  }
  if (cmd === 'setup') {
    hold('desktop');
    const t = new DesktopTarget();
    if (!(await noLeftover(t))) return 3;
    await setupDesktop(t);
    console.log('ready: the test Anki runs on the new test profile; `clean` closes it and removes the profile');
    return 0;
  }
  if (cmd === 'clean') {
    hold('desktop');
    const t = new DesktopTarget();
    if (await t.running()) console.log('test Anki:', await t.stop());
    console.log(await t.remove());
    console.log('lease:', locks.release(LEASE.desktop));
    return 0;
  }
  if (cmd === 'start') {
    hold('desktop');
    console.log('desktop test Anki:', await new DesktopTarget().start({ closeUserAnki: !!args['close-user-anki'] }));
    return 0;
  }
  if (cmd === 'stop') {
    hold('desktop');
    console.log('desktop test Anki:', await new DesktopTarget().stop());
    console.log('lease:', locks.release(LEASE.desktop));
    return 0;
  }
  if (cmd === 'deploy') {
    const target = args.target || 'desktop';
    if (target === 'android') {
      hold('android');
      console.log(await new AndroidTarget(args.device).deploy());
      return 0;
    }
    if (target === 'user') {
      // Your own Anki: dry run unless --yes.
      const changes = await deploy(DESKTOP.userPort, { apply: !!args.yes });
      if (!changes.length) console.log('your Anki is already up to date');
      else {
        console.log((args.yes ? 'Applied' : 'Would apply (dry run; pass --yes to apply)') + ' to YOUR Anki:');
        changes.forEach(c => console.log('  - ' + c));
        if (args.yes) console.log('Restart Anki (and resync phones) so the reviewers load the new _knightly.js.');
      }
      return 0;
    }
    hold('desktop');
    const t = new DesktopTarget();
    await t.assertSafe();
    const changes = await deploy(DESKTOP.port, { apply: true });
    console.log(changes.length ? 'test profile updated:\n  - ' + changes.join('\n  - ') : 'test profile already up to date');
    return 0;
  }
  if (cmd === 'import') {
    if (args.target === 'desktop') {
      hold('desktop');
      console.log(await importSample(new DesktopTarget()));
      return 0;
    }
    if ((args.target || 'android') !== 'android') throw new Error('import does --target desktop or android');
    hold('android');
    console.log(await new AndroidTarget(args.device).importApkg(process.env.KR_SAMPLE_APKG ? CARD_DIR + process.env.KR_SAMPLE_APKG : undefined));
    return 0;
  }
  if (cmd === 'reset') {
    hold('desktop');
    const t = new DesktopTarget();
    await t.assertSafe();
    const ids = await t.ac('findCards', { query: `deck:"${SAMPLE_DECK}"` });
    await t.ac('forgetCards', { cards: ids });
    console.log('made', ids.length, 'sample cards new again');
    return 0;
  }
  if (cmd === 'status') {
    for (const t of targets()) {
      try {
        hold(t.name);
        await t.assertSafe();
        const page = await t.openDeck();
        const s = await card.waitMounted(page);
        console.log(`${t.name}: OK, card ${s.n} (${s.side}): ${s.status}`);
      } catch (e) {
        console.log(`${t.name}: NOT READY, ${e.message}`);
      } finally {
        t.disconnect();
      }
    }
    return 0;
  }
  if (cmd !== 'test') throw new Error('unknown command ' + cmd);
  targetNames().forEach(hold); // before any scenario, so a busy resource stops the run at once

  const all = [];
  const notes = [];
  for (const t of targets()) {
    if (t.name === 'desktop' && !(await noLeftover(t))) {
      console.log('lease:', locks.release(LEASE.desktop));
      return 3;
    }
    const mine = [];
    try {
      if (t.name === 'desktop') await setupDesktop(t);
      mine.push(...(await runScenarios(t)));
    } catch (e) {
      console.log(`ERROR ${t.name}: ${e.message}`);
      mine.push({ target: t.name, scenario: '(setup)', status: 'ERROR', note: e.message });
    }
    if (t.name === 'desktop') notes.push(...(await finishDesktop(t, mine)).filter(p => p.startsWith('Anki logged') || p.startsWith('could not')));
    all.push(...mine);
  }
  const count = st => all.filter(r => r.status === st).length;
  console.log(
    `\n${count('PASS')} passed, ${count('FAIL')} failed, ${count('ERROR')} errors, ${count('SKIP')} skipped, of ${all.length}.` +
      ' Screenshots: e2e/out/<target>/',
  );
  notes.forEach(n => console.log('\n' + n));
  return all.every(r => r.status === 'PASS') && !notes.length ? 0 : 1;
}

main().then(
  code => process.exit(code),
  e => {
    console.error('error:', e.message);
    process.exit(2);
  },
);
