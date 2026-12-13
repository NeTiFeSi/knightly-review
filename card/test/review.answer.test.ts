import { describe, expect, it } from 'vitest';
import { answerReview } from '../src/review';

const fake = (scores: Record<string, number | { score: number; best?: string }>) => {
  const calls: string[] = [];
  return {
    calls,
    judge: async (fen: string) => {
      calls.push('judge:' + fen);
      return scores[fen];
    },
    maia: async (fen: string, _prior: string[], self: number, oppo: number) => {
      calls.push(`maia:${fen}:${self}:${oppo}`);
      return { uci: 'g8f6', win: 0.5 };
    },
  };
};

describe('answerReview', () => {
  it('a move the note stores is accepted without asking lite', async () => {
    const e = fake({});
    const a = await answerReview(e, 'before', 'after', 'd2d4', true, 1500);
    expect(a).toEqual({ accepted: true, via: 'note', loss: 0, reply: 'g8f6' });
    expect(e.calls.some(c => c.startsWith('judge:'))).toBe(false);
  });

  it('a move the note does not store is judged by lite, and accepted within the margin', async () => {
    const e = fake({ before: { score: 0.6, best: 'e2e4' }, after: 0.4 });
    const a = await answerReview(e, 'before', 'after', 'a2a3', false, 1500);
    expect(a.accepted).toBe(true);
    expect(a.via).toBe('lite');
    expect(a.reply).toBe('g8f6');
  });

  it('a move lite rejects gets no reply and is not accepted', async () => {
    const e = fake({ before: { score: 0.6, best: 'e2e4' }, after: 0.55 });
    const a = await answerReview(e, 'before', 'after', 'a2a3', false, 1500);
    expect(a.accepted).toBe(false);
    expect(a.reply).toBeUndefined();
    expect(e.calls.some(c => c.startsWith('maia:'))).toBe(false);
  });

  it('Maia plays the reply at the user\'s Elo, for the position after the move', async () => {
    const e = fake({});
    await answerReview(e, 'before', 'after', 'd2d4', true, 1732);
    expect(e.calls).toEqual(['maia:after:1732:1732']);
  });
});

describe('isReviewNote', () => {
  it('reads the marker the desktop writes, and nothing else', async () => {
    const { isReviewNote } = await import('../src/review');
    expect(isReviewNote(new Map([['KRReview', '1']]))).toBe(true);
    expect(isReviewNote(new Map([['Event', 'x']]))).toBe(false);
    expect(isReviewNote(new Map([['KRReview', '0']]))).toBe(false);
  });
});
