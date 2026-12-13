// The review note's judgement (#138): a move the note does not store is judged by Stockfish lite, at the same
// node count as the play-out. Accepted when it loses at most `goodMove` win% points against lite's best move, as the
// annotation's good moves do (`good_move`, 3 by default).
import type { Engines, Judgement } from './playout';

export const GOOD_MOVE = 3;

export interface Verdict {
  accepted: boolean;
  /** Win% points the move gives up against lite's best move (0 when it is the best). */
  loss: number;
  /** Lite's best move at the position before the answer (UCI), when lite gave one. */
  best?: string;
}

function parts(j: number | Judgement): { score: number; best?: string } {
  return typeof j === 'number' ? { score: j } : j;
}

/**
 * Judge the answer `uci` at `fenBefore` (the side to move is the user). `fenAfter` is the position after it: lite's
 * score there is the opponent's, so the user's is its complement.
 */
export async function judgeReviewMove(
  engines: Pick<Engines, 'judge'>,
  fenBefore: string,
  fenAfter: string,
  uci: string,
  goodMove: number = GOOD_MOVE,
): Promise<Verdict> {
  const before = parts(await engines.judge(fenBefore));
  if (before.best === uci) return { accepted: true, loss: 0, best: before.best };
  const after = parts(await engines.judge(fenAfter));
  const user = 1 - after.score;
  const loss = Math.max(0, (before.score - user) * 100);
  return { accepted: loss <= goodMove + 1e-9, loss, best: before.best };
}
