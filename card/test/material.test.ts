import { describe, expect, it } from 'vitest';
import { materialOf } from '../src/material';

const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

describe('the captured pieces', () => {
  it('are none at the start', () => {
    expect(materialOf(START, START, 'white')).toEqual({ taken: [], ahead: 0 });
  });

  it('are what the other side no longer has, and only the side ahead has a lead', () => {
    const fen = 'r1bqkb1r/ppp2ppp/2n5/3np1N1/2B5/8/PPPP1PPP/RNB1K2R w KQkq - 0 6'; // White lost a pawn and the queen
    expect(materialOf(fen, START, 'white')).toEqual({ taken: [['pawn', 1]], ahead: 0 });
    expect(materialOf(fen, START, 'black')).toEqual({ taken: [['pawn', 1], ['queen', 1]], ahead: 9 });
  });

  it('have no lead when they are worth the same', () => {
    const fen = 'r1bqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RN1QKBNR w KQkq - 0 1'; // a knight for a bishop
    expect(materialOf(fen, START, 'white')).toEqual({ taken: [['knight', 1]], ahead: 0 });
    expect(materialOf(fen, START, 'black')).toEqual({ taken: [['bishop', 1]], ahead: 0 });
  });

  it('count a promoted pawn as gone, and the new queen in the lead', () => {
    const start = '4k3/P7/8/8/8/8/8/4K3 w - - 0 1';
    const fen = 'Q3k3/8/8/8/8/8/8/4K3 b - - 0 1';
    expect(materialOf(fen, start, 'white')).toEqual({ taken: [], ahead: 9 });
    expect(materialOf(fen, start, 'black')).toEqual({ taken: [['pawn', 1]], ahead: 0 });
  });

  it('are counted from the position the game began with', () => {
    const odds = START.replace('RNBQKBNR', 'RNB1KBNR');
    expect(materialOf(odds, odds, 'black')).toEqual({ taken: [], ahead: 9 });
  });
});
