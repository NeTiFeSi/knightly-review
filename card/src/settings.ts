// Per-device settings (overrides on top of the template's KR_CONFIG) and the
// optional desktop add-on that writes settings into the template itself.
import type { Config } from './cardRef';

const KEY = 'kr:settings:v1';
const COOKIE = 'kr_settings';

function readCookie(): string | undefined {
  try {
    const m = new RegExp('(?:^|;\\s*)' + COOKIE + '=([^;]*)').exec(document.cookie);
    return m ? decodeURIComponent(m[1]) : undefined;
  } catch (_) {
    return undefined;
  }
}

function writeCookie(value: string | undefined): void {
  try {
    document.cookie =
      COOKIE +
      '=' +
      (value === undefined ? '; max-age=0' : encodeURIComponent(value) + '; max-age=315360000') +
      '; path=/; SameSite=Lax';
  } catch (_) {
    /* cookies may be blocked */
  }
}

const SEEN = 'kr:seen:';

/**
 * Whether `what` (letters, digits, `_`) was seen on this device before; marks it seen unless `mark` is false. For
 * one-time notes. Where nothing can be stored, says seen (a note shown on every card would be worse than one never
 * shown).
 */
export function seenBefore(what: string, mark = true): boolean {
  if (!/^\w+$/.test(what)) throw new Error('seenBefore: bad name ' + what);
  const key = SEEN + what;
  const cookie = 'kr_seen_' + what;
  const inCookie = () => {
    try {
      return new RegExp('(?:^|;\\s*)' + cookie + '=1').test(document.cookie);
    } catch (_) {
      return false;
    }
  };
  try {
    if (localStorage.getItem(key) === '1') return true;
  } catch (_) {
    /* no localStorage: the cookie */
  }
  if (inCookie()) return true;
  if (!mark) return !storageWorks();
  try {
    localStorage.setItem(key, '1');
    if (localStorage.getItem(key) === '1') return false;
  } catch (_) {
    /* the cookie, then */
  }
  try {
    document.cookie = cookie + '=1; max-age=315360000; path=/; SameSite=Lax';
  } catch (_) {
    /* nothing stores it */
  }
  return !inCookie();
}

/** Raw per-device overrides (validated by the caller). */
export function loadOverrides(): unknown {
  let raw: string | null | undefined;
  try {
    raw = localStorage.getItem(KEY);
  } catch (_) {
    raw = undefined;
  }
  if (!raw) raw = readCookie();
  if (!raw) return undefined;
  try {
    return JSON.parse(raw);
  } catch (_) {
    return undefined;
  }
}

/** Store overrides; an empty object clears them. Returns false if nothing could store them. */
export function saveOverrides(o: Partial<Config>): boolean {
  if (!Object.keys(o).length) {
    clearOverrides();
    return true;
  }
  const json = JSON.stringify(o);
  let ok = false;
  try {
    localStorage.setItem(KEY, json);
    ok = localStorage.getItem(KEY) === json;
  } catch (_) {
    /* blocked */
  }
  writeCookie(json);
  return ok || readCookie() === json;
}

export function clearOverrides(): void {
  try {
    localStorage.removeItem(KEY);
  } catch (_) {
    /* blocked */
  }
  writeCookie(undefined);
}

/** Whether this webview can store settings at all. */
export function storageWorks(): boolean {
  const probe = 'kr:probe';
  try {
    localStorage.setItem(probe, '1');
    const ok = localStorage.getItem(probe) === '1';
    localStorage.removeItem(probe);
    if (ok) return true;
  } catch (_) {
    /* try cookies */
  }
  try {
    document.cookie = 'kr_probe=1; path=/; SameSite=Lax';
    const ok = /(?:^|;\s*)kr_probe=1/.test(document.cookie);
    document.cookie = 'kr_probe=; max-age=0; path=/; SameSite=Lax';
    return ok;
  } catch (_) {
    return false;
  }
}

// ---------------------------------------------------------------------------
// Desktop add-on bridge (addon/knightly_review): pycmd('kr:…', callback).

type PyCmd = (cmd: string, cb?: (r: unknown) => void) => unknown;

function pycmdFn(): PyCmd | undefined {
  const w = window as unknown as { pycmd?: PyCmd };
  return typeof w.pycmd === 'function' ? w.pycmd : undefined;
}

/** True on Anki desktop, where browser storage is wiped on restart. */
export function isDesktop(): boolean {
  return !!pycmdFn();
}

function call(cmd: string, timeout = 1500): Promise<unknown> {
  const py = pycmdFn();
  if (!py) return Promise.resolve(undefined);
  return new Promise(resolve => {
    const t = window.setTimeout(() => resolve(undefined), timeout);
    try {
      py(cmd, r => {
        clearTimeout(t);
        resolve(r);
      });
    } catch (_) {
      clearTimeout(t);
      resolve(undefined);
    }
  });
}

let helloCache: Promise<unknown> | undefined;

/** The add-on's answer to kr:hello ({kr: 1, version, engine?}), or undefined. Cached per page. */
export function addonHello(): Promise<unknown> {
  if (!helloCache) helloCache = call('kr:hello');
  return helloCache;
}

/**
 * Whether this window grades a card it answers: false in the desktop add-on's previewers and card layout window
 * (they ignore a grade); true where the add-on says it is the reviewer, or doesn't answer (no add-on: unknown).
 */
export function inReviewer(): Promise<boolean> {
  return addonHello().then(r => !(r && typeof r === 'object' && 'where' in r) || (r as { where?: unknown }).where === 'reviewer');
}

/** Whether the Knightly Review desktop add-on answers for a card (not in a window with none, such as the card layout). */
export function addonAvailable(): Promise<boolean> {
  return addonHello().then(
    r => !!r && typeof r === 'object' && (r as { kr?: unknown }).kr === 1 && (r as { where?: unknown }).where !== 'other',
  );
}

/**
 * `seenBefore`, kept by the desktop add-on too where there is one: Anki desktop clears the webview's storage at each
 * start, so a one-time note would come back every session.
 */
export function seenOnce(what: string): Promise<boolean> {
  return addonHello().then(r => {
    const kept = r && typeof r === 'object' ? (r as { seen?: unknown }).seen : undefined;
    if (Array.isArray(kept) && kept.includes(what)) return true;
    const seen = seenBefore(what);
    if (Array.isArray(kept)) void call('kr:seen:' + what); // the add-on lacks it: told now (also if a first try failed)
    return seen;
  });
}

export interface SaveReply {
  ok: boolean;
  error?: string;
  /** Saved, but something the settings need is missing (the play-out's engines). */
  warning?: string;
}

/**
 * Ask the add-on to write `cfg` into this card's note type (front and back). With the play-out on, the add-on also
 * copies its engines (about 39 MB) into the media before it answers: a slow disk can take a while.
 */
export function saveToTemplate(cfg: Config): Promise<SaveReply> {
  return call('kr:config:' + JSON.stringify(cfg), cfg.playOut ? 60000 : 5000).then(r => {
    if (r && typeof r === 'object' && (r as SaveReply).ok === true) {
      const w = (r as SaveReply).warning;
      return typeof w === 'string' ? { ok: true, warning: w } : { ok: true };
    }
    const err = r && typeof r === 'object' ? (r as SaveReply).error : undefined;
    return { ok: false, error: err || 'The add-on did not answer.' };
  });
}
