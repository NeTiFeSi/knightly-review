// The front's first try and how it went on, for the back. Anki keeps the page between the two sides on most clients;
// sessionStorage covers the ones that don't.
import type { Progress, Verdict } from './moves';

export interface Attempt {
  uci: string;
  verdict: Verdict;
  progress: Progress;
}

const attempts: Record<string, Attempt> = {};

export function remember(key: string, a: Attempt | undefined): void {
  if (a) attempts[key] = a;
  else delete attempts[key];
  try {
    if (a) sessionStorage.setItem('kr-game:' + key, JSON.stringify(a));
    else sessionStorage.removeItem('kr-game:' + key);
  } catch (_) {
    /* no storage */
  }
}

export function recall(key: string): Attempt | undefined {
  if (attempts[key]) return attempts[key];
  try {
    const raw = sessionStorage.getItem('kr-game:' + key);
    return raw ? (JSON.parse(raw) as Attempt) : undefined;
  } catch (_) {
    return undefined;
  }
}
