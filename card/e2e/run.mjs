#!/usr/bin/env node
// Knightly Review end-to-end runner for real Anki (desktop) and AnkiDroid (phone).
//
//   node e2e/run.mjs [test] [--target desktop|android|both] [--only a,b] [--device ip:port]
//   node e2e/run.mjs start [--close-user-anki]     start the isolated desktop test Anki
//   node e2e/run.mjs stop                          close it
//   node e2e/run.mjs deploy --target desktop|android   push dist/ into the test profile / test app
//   node e2e/run.mjs deploy --target user [--yes]  push dist/ into YOUR Anki (dry run without --yes)
//   node e2e/run.mjs import --target android       import dist/knightly-sample.apkg into the test app (after npm run apkg)
//   node e2e/run.mjs status [--target ...]         is everything reachable? what card is on screen?
//   node e2e/run.mjs reset --target desktop        make every sample card new again
//   node e2e/run.mjs list                          list scenarios
//   node e2e/run.mjs locks                         who holds the test Anki, the test phone, Stockfish
//   node e2e/run.mjs release [--target ...]        give back this worktree's lease (stop releases desktop)
//
// Every command that drives the test Anki or the test phone takes (or renews) that resource's lease for this
// worktree first, and refuses while another worktree holds it (lib/locks.mjs).
import * as card from './lib/card.mjs';
import { Fail, outDir, parseArgs, SAMPLE_DECK } from './lib/common.mjs';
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
      }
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
    if ((args.target || 'android') !== 'android') throw new Error('import only does the Android test app; import the .apkg by hand on desktop');
    hold('android');
    console.log(await new AndroidTarget(args.device).importApkg());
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
  for (const t of targets()) {
    try {
      all.push(...(await runScenarios(t)));
    } catch (e) {
      console.log(`ERROR ${t.name}: ${e.message}`);
      all.push({ target: t.name, scenario: '(setup)', status: 'ERROR', note: e.message });
    }
  }
  const bad = all.filter(r => r.status === 'FAIL' || r.status === 'ERROR');
  console.log(`\n${all.length - bad.length}/${all.length} passed. Screenshots: e2e/out/<target>/`);
  return bad.length ? 1 : 0;
}

main().then(
  code => process.exit(code),
  e => {
    console.error('error:', e.message);
    process.exit(2);
  },
);
