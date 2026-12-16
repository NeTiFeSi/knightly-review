// What a Stockfish search says about each move: the mark and the numbers the arrows show. The same rules as the
// add-on's (core/knightly/nags.py and winpct.py).
import type { LiveMove } from '../arrows';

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
      info: { sf: i + 1, loss: Math.round(loss(best, l, white) * 10) / 10, maia: rank + 1, p: Math.round(p * 1000) / 1000 },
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
