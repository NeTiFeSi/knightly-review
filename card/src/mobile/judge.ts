// What a Stockfish search says about each move: the mark and the numbers the arrows show. The same rules as the
// add-on's (core/knightly/nags.py and winpct.py).
import type { LiveMove, Threat } from '../arrows';

/** An evaluation from White's side: centipawns, or moves to a mate (negative: Black mates). */
export interface Score {
  cp: number | null;
  mate: number | null;
}

export function win(s: Score, white: boolean): number {
  if (s.mate !== null) return s.mate > 0 === white ? 100 : 0;
  const cp = Math.max(-1000, Math.min(1000, s.cp || 0)) * (white ? 1 : -1);
  return 100 / (1 + Math.exp(-0.00368208 * cp));
}

export const loss = (best: Score, move: Score, white: boolean) => Math.max(0, win(best, white) - win(move, white));

function mateFor(s: Score, white: boolean): number | null {
  return s.mate !== null && s.mate > 0 === white ? Math.abs(s.mate) : null;
}

export function bad(best: Score, move: Score, white: boolean): number {
  const lost = loss(best, move, white);
  if (lost > 20) return 4;
  const mate = mateFor(best, white);
  if (mate !== null) {
    const kept = mateFor(move, white);
    if (kept === null) return 2;
    if (kept > mate) return 6;
  }
  if (lost >= 10) return 2;
  return lost >= 5 ? 6 : 0;
}

export interface Line extends Score {
  uci: string;
}

export type Policy = [string, number][];

/** Every move of a search (best first), judged. `legal`: how many moves the position has. */
export function judge(lines: Line[], legal: number, white: boolean, policy: Policy): LiveMove[] {
  if (!lines.length) return [];
  const best = lines[0];
  let holding = lines.filter(l => !bad(best, l, white) && loss(best, l, white) <= 2);
  if (holding.length === legal) holding = [];
  const only =
    holding.length === 1 && holding[0] === best && lines.length > 1 && lines.slice(1).every(l => loss(best, l, white) >= 10);
  return lines.map((l, i) => {
    const rank = policy.findIndex(([uci]) => uci === l.uci);
    const p = rank < 0 ? 0 : policy[rank][1];
    let nag = 0;
    if (lines.length > 1) {
      nag = bad(best, l, white);
      if (!nag && holding.indexOf(l) >= 0) nag = only ? (p < 0.1 ? 3 : 7) : 1;
    }
    return {
      uci: l.uci,
      san: '',
      nag,
      cp: l.cp,
      mate: l.mate,
      info: {
        ...{ sf: i + 1, loss: Math.round(loss(best, l, white) * 10) / 10 },
        // Without Maia-3 its numbers are not known, which is not the same as 0.
        ...(policy.length ? { maia: rank + 1, p: Math.round(p * 1000) / 1000 } : {}),
      },
    };
  });
}

/** The moves of `policy` (most likely first) that are drawn for the opponent: up to 80 % of it, six at most. */
export function likely(policy: Policy): string[] {
  const out: string[] = [];
  let total = 0;
  for (const [uci, p] of policy) {
    if (out.length === 6 || total >= 0.8) break;
    out.push(uci);
    total += p;
  }
  return out;
}

// The threats, by the rules of core/knightly/explore.py.
export const THREAT_LINES = 5;
const THREAT_GAIN = 5;
const FREE_MOVE = 6;
const LEVEL = 50;
const DECIDED = 700;
const DECIDED_GAIN = 0.25;
const GOOD = [1, 3, 7];

const centipawns = (s: Score, white: boolean) =>
  (s.mate !== null ? Math.sign(s.mate) * 10000 : s.cp || 0) * (white ? 1 : -1);

function isThreat(after: Score, now: Score, first: Score[], white: boolean): boolean {
  const mate = mateFor(after, white);
  const had = mateFor(now, white);
  if (mate !== null && (had === null || mate <= had - 2)) return true; // a free move alone makes a mate one shorter
  const enough = first.length === THREAT_LINES;
  const before = win(now, white);
  const free = enough ? Math.max(0, win(first[THREAT_LINES - 1], white) - before) : 0;
  if (win(after, white) - before - Math.min(free, Math.max(FREE_MOVE, LEVEL - before)) >= THREAT_GAIN) return true;
  if (!enough || mate !== null) return false;
  const cp = Math.max(centipawns(now, white), centipawns(first[2], white));
  return Math.abs(cp) >= DECIDED && centipawns(after, white) - cp >= DECIDED_GAIN * Math.abs(cp);
}

/** The moves of `lines` that win something over `now`, the position as it is, beyond what any free move does, and that
 * Stockfish finds good or Maia-3 expects. `lines`: searches with the other side (`white`) to move; they need not have
 * every move. `first`: the `THREAT_LINES` best, or fewer if there are no more. */
export function threats(
  now: Score,
  first: Score[],
  lines: Line[],
  legal: number,
  white: boolean,
  policy: Policy,
): Threat[] {
  const value = (s: Score) => {
    if (s.mate !== null) return s.mate > 0 === white ? 1000 - Math.abs(s.mate) : Math.abs(s.mate) - 1000;
    return win(s, white);
  };
  const sorted = [...lines].sort((a, b) => value(b) - value(a));
  const expected = new Set(likely(policy));
  const out: Threat[] = [];
  for (const m of judge(sorted, legal, white, policy)) {
    if (!(expected.has(m.uci) || GOOD.includes(m.nag)) || !isThreat(m, now, first, white)) continue;
    const { sf: _, ...info } = m.info;
    const gain = Math.round((win(m, white) - win(now, white)) * 10) / 10;
    const pawns = Math.round((centipawns(m, white) - centipawns(now, white)) / 10) / 10;
    const scored = m.mate === null && now.mate === null;
    out.push({ ...m, expected: expected.has(m.uci), info: { ...info, gain, ...(scored ? { pawns } : {}) } });
  }
  return out;
}
