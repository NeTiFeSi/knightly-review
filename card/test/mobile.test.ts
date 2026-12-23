import { describe, expect, it } from 'vitest';
import { judge, likely, threats, win } from '../src/mobile/judge';
import { encode, legalMoves, moveIndex, outcomeOf, passed, policyOf } from '../src/mobile/maia';

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const line = (uci: string, cp: number) => ({ uci, cp, mate: null });

describe('judging a search on the phone', () => {
  it('uses the win% of the add-on', () => {
    expect(win({ cp: 0, mate: null }, true)).toBeCloseTo(50);
    expect(win({ cp: null, mate: -3 }, false)).toBe(100);
  });

  it('marks as the add-on does', () => {
    const moves = judge([line('e2e4', 30), line('d2d4', 25), line('g1f3', -40), line('f2f3', -400)], 20, true, []);
    expect(moves.map(m => m.nag)).toEqual([1, 1, 6, 4]);
  });

  it('knows an only move', () => {
    expect(judge([line('e2e4', 30), line('d2d4', -300)], 20, true, [['e2e4', 0.6]])[0].nag).toBe(7);
  });

  it('draws Maia-3’s moves up to 80 %', () => {
    expect(likely([['a', 0.5], ['b', 0.35], ['c', 0.1]])).toEqual(['a', 'b']);
  });
});

describe('Maia-3 on the phone', () => {
  it('indexes moves from the side to move', () => {
    expect(moveIndex('e2e4', false)).toBe(12 * 64 + 28);
    expect(moveIndex('e7e5', true)).toBe(12 * 64 + 28);
    expect(moveIndex('a7a8q', false)).toBe(4096);
  });

  it('sees the same board from either side of a mirrored position', () => {
    const black = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 0 1';
    expect(encode([black])).toEqual(encode([START]));
  });

  it('lists castling once, in both notations', () => {
    const moves = legalMoves('r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1').filter(m => m.uci === 'e1h1' || m.uci === 'e1g1');
    expect(moves).toEqual([{ uci: 'e1h1', standard: 'e1g1' }]);
  });

  it('gives a probability to every legal move', () => {
    const p = policyOf(new Float32Array(4352), START);
    expect(p).toHaveLength(20);
    expect(p[0][1]).toBeCloseTo(0.05);
  });

  it('turns the value into White’s score', () => {
    expect(outcomeOf([0, 0, 0], START)).toBeCloseTo(0.5);
    expect(outcomeOf([-20, -20, 0], START.replace(' w ', ' b '))).toBeCloseTo(0);
  });
});

describe('the threats on the phone', () => {
  type Score = Parameters<typeof threats>[0];
  const found = (now: Score, lines: Parameters<typeof threats>[2], free?: Score) =>
    threats(now, free ? [now, now, free, free, free] : [], lines, 20, true, [['d2d4', 0.6], ['a2a3', 0.3]]).map(t => [t.uci, t.expected, t.info.gain]);

  it('are the add-on’s', () => {
    // a search of the missing moves comes after the first: they are sorted again
    const lines = [line('d2d4', 100), line('g1f3', 90), line('a2a3', 30), line('e2e4', 200)];
    expect(found({ cp: 0, mate: null }, lines)).toEqual([
      ['e2e4', false, 17.6],
      ['d2d4', true, 9.1],
    ]);
    expect(found({ cp: 180, mate: null }, lines)).toEqual([]);
  });

  it('include a mate in a won position', () => {
    const lines = [{ uci: 'e2e4', cp: null, mate: 2 }, line('d2d4', 950)];
    expect(found({ cp: 990, mate: null }, lines).map(t => t[0])).toEqual(['e2e4']);
    expect(found({ cp: null, mate: 3 }, lines)).toEqual([]);
    expect(found({ cp: null, mate: 4 }, lines).map(t => t[0])).toEqual(['e2e4']);
  });

  it('win more than any free move, or a lot in a decided game', () => {
    const cp = (n: number) => ({ cp: n, mate: null });
    const names = (...args: Parameters<typeof found>) => found(...args).map(t => t[0]);
    expect(names(cp(0), [line('e2e4', 150), line('d2d4', 70)], cp(50))).toEqual(['e2e4']);
    expect(names(cp(0), [line('e2e4', 410), line('d2d4', 400)], cp(400))).toEqual(['e2e4', 'd2d4']);
    // the phone's Stockfish gives about twice the desktop's scores
    for (const scale of [1, 2]) {
      const at = (after: number) =>
        names(cp(-1450 * scale), [line('e2e4', after * scale), line('d2d4', -1400 * scale)], cp(-1400 * scale));
      expect(at(-900)).toEqual(['e2e4']);
      expect(at(-1200)).toEqual([]);
    }
  });

  it('are looked for after a pass, which is not possible in check', () => {
    expect(passed(START)!.split(' ')[1]).toBe('b');
    expect(passed('rnbqkbnr/1pp1pppp/p7/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3')!.split(' ').slice(1, 4)).toEqual(['b', 'KQkq', '-']);
    expect(passed('rnbqkbnr/1pp1pppp/p7/1B1pP3/8/8/PPPP1PPP/RNBQK1NR b KQkq - 1 3')).toBeUndefined();
  });
});
