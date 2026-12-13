import { describe, expect, it } from 'vitest';
import { judgeReviewMove } from '../src/review';

// Lite's scores: the side to move at each position, 0..1.
const engines = (scores: Record<string, number | { score: number; best?: string }>) => ({
  judge: async (fen: string) => scores[fen],
});

describe('judgeReviewMove', () => {
  it('accepts the best move without asking after it', async () => {
    const e = engines({ before: { score: 0.6, best: 'e2e4' } });
    const v = await judgeReviewMove(e, 'before', 'after', 'e2e4');
    expect(v).toEqual({ accepted: true, loss: 0, best: 'e2e4' });
  });

  it('accepts a move within the good-move margin, and rejects one beyond it', async () => {
    // user's score after the move: 1 - 0.55 = 0.45, against 0.60 for the best: a loss of 15 win% points
    const far = await judgeReviewMove(engines({ before: { score: 0.6, best: 'e2e4' }, after: 0.55 }), 'before', 'after', 'a2a3');
    expect(far.accepted).toBe(false);
    expect(far.loss).toBeCloseTo(15, 5);
    // user's score after: 1 - 0.4 = 0.6, the same as the best: a loss of 0, accepted
    const same = await judgeReviewMove(engines({ before: { score: 0.6, best: 'e2e4' }, after: 0.4 }), 'before', 'after', 'a2a3');
    expect(same.accepted).toBe(true);
  });

  it('a bare number from lite has no best move, and still judges', async () => {
    const v = await judgeReviewMove(engines({ before: 0.5, after: 0.5 }), 'before', 'after', 'a2a3');
    expect(v.accepted).toBe(true);
    expect(v.best).toBeUndefined();
  });
});
