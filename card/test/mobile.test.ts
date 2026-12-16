import { describe, expect, it } from 'vitest';
import { judge, likely, win } from '../src/mobile/judge';
import { encode, legalMoves, moveIndex, outcomeOf, policyOf } from '../src/mobile/maia';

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
