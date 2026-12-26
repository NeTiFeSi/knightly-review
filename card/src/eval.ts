// Static engine evaluations from `[%eval …]` PGN comment commands.
import type { Evaluation } from 'chessops/pgn';

export type { Evaluation };

export function formatEval(ev: Evaluation): string {
  if ('mate' in ev) return '#' + ev.mate;
  const p = ev.pawns;
  if (Math.abs(p) < 0.005) return '0.0';
  return (p > 0 ? '+' : '−') + Math.abs(p).toFixed(Math.abs(p) >= 10 ? 0 : 1);
}

/** Share of the bar that belongs to White, 0..1 (`winOf`). */
export function whiteShare(ev: Evaluation): number {
  if ('mate' in ev) return ev.mate > 0 ? 1 : ev.mate < 0 ? 0 : 0.5;
  return winOf(ev.pawns * 100) / 100;
}

/** The win% of a side that is `cp` centipawns ahead, as Lichess counts it. */
export function winOf(cp: number): number {
  return 100 / (1 + Math.exp(-0.00368208 * Math.max(-1000, Math.min(1000, cp))));
}

/** The evaluation of a move as a search gives it, from White's side. */
export function evaluationOf(m: { cp: number | null; mate: number | null }): Evaluation {
  return m.mate !== null ? { mate: m.mate } : { pawns: (m.cp || 0) / 100 };
}
