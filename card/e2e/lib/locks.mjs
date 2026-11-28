// Leases on the shared test resources, so several worktrees (several Claude Code sessions) of this repository
// never drive the same test Anki or test phone at once.
//
// A lease is a JSON file in the machine-wide lock folder, shared by every worktree and by core/knightly/locks.py
// (which holds the Stockfish lock there):
//   $KNIGHTLY_LOCK_DIR, else $XDG_RUNTIME_DIR/knightly-review/locks, else ~/.cache/knightly-review/locks.
// Its owner is the worktree (its top folder), so the separate commands of one session share it. Each command
// renews it; it ends with `stop` (desktop) or `release`, or when it expires (its owner stopped renewing it).
//
//   anki-test   the desktop test Anki (base folder, profile, AnkiConnect 8766, DevTools 9222)
//   ankidroid   the AnkiDroid test app on the phone (adb)
import { execFileSync } from 'node:child_process';
import { mkdirSync, readdirSync, readFileSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { E2E_DIR } from './common.mjs';

export const LEASE_MINUTES = { 'anki-test': 60, ankidroid: 30 };

export function lockDir() {
  const env = process.env;
  const dir =
    env.KNIGHTLY_LOCK_DIR ||
    (env.XDG_RUNTIME_DIR ? join(env.XDG_RUNTIME_DIR, 'knightly-review', 'locks') : join(homedir(), '.cache', 'knightly-review', 'locks'));
  mkdirSync(dir, { recursive: true });
  return dir;
}

/** This worktree: the lease owner. */
export function owner() {
  try {
    return execFileSync('git', ['rev-parse', '--show-toplevel'], { cwd: E2E_DIR, encoding: 'utf8' }).trim();
  } catch (_) {
    return E2E_DIR;
  }
}

function alive(pid) {
  if (!pid) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e.code === 'EPERM';
  }
}

const file = name => join(lockDir(), name + '.lease.json');

function read(name) {
  try {
    return JSON.parse(readFileSync(file(name), 'utf8'));
  } catch (_) {
    return null;
  }
}

/** Why `lease` no longer holds (null while it does). */
function staleness(lease, now = Date.now()) {
  if (!lease) return 'missing';
  if (lease.expires < now) return 'expired';
  return null;
}

function describe(name, l) {
  const mins = Math.max(0, Math.round((l.expires - Date.now()) / 60000));
  return `${name} is in use by ${l.owner} (${l.command}, since ${new Date(l.started).toLocaleTimeString()}, ${mins} min left)`;
}

/** Take or renew the lease `name` for this worktree. Throws when another worktree holds it. */
export function acquire(name, { command = '' } = {}) {
  const me = owner();
  const minutes = LEASE_MINUTES[name] || 30;
  for (let attempt = 0; attempt < 3; attempt++) {
    const now = Date.now();
    const lease = {
      name,
      owner: me,
      pid: process.pid,
      command,
      started: now,
      expires: now + minutes * 60000,
    };
    try {
      writeFileSync(file(name), JSON.stringify(lease, null, 2) + '\n', { flag: 'wx' });
      return lease;
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
    }
    const cur = read(name);
    if (cur && cur.owner === me) {
      const renewed = { ...cur, pid: process.pid, command: command || cur.command, expires: now + minutes * 60000 };
      writeFileSync(file(name), JSON.stringify(renewed, null, 2) + '\n');
      return renewed;
    }
    if (cur && !staleness(cur)) throw new Error(describe(name, cur) + '. Wait for it, or ask that session to release it.');
    // Stale (or unreadable): move it aside atomically, so only one waiting worktree takes it over.
    try {
      renameSync(file(name), file(name) + '.stale-' + process.pid);
      unlinkSync(file(name) + '.stale-' + process.pid);
    } catch (_) {
      /* another worktree took it over first: try again */
    }
  }
  throw new Error('could not take the ' + name + ' lease');
}

/** Give the lease back (only when this worktree holds it). */
export function release(name) {
  const cur = read(name);
  if (!cur) return 'not held';
  if (cur.owner !== owner()) return 'held by ' + cur.owner + ', left alone';
  unlinkSync(file(name));
  return 'released';
}

/** Every lease and lock in the folder, for `run.mjs locks`. */
export function list() {
  const out = [];
  for (const f of readdirSync(lockDir())) {
    const p = join(lockDir(), f);
    if (f.endsWith('.lease.json')) {
      const l = read(f.slice(0, -'.lease.json'.length));
      if (l) out.push({ ...l, state: staleness(l) || 'held' });
    } else if (f.endsWith('.holder.json')) {
      // A kernel lock (core/knightly/locks.py): the holder file says who has it while its process lives.
      try {
        const h = JSON.parse(readFileSync(p, 'utf8'));
        out.push({ ...h, name: f.slice(0, -'.holder.json'.length), state: alive(h.pid) ? 'held' : 'free' });
      } catch (_) {}
    }
  }
  return out;
}
