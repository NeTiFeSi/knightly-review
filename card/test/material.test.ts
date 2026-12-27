import { describe, expect, it } from 'vitest';
import { materialOf } from '../src/material';
import { MoveNode, parseGame } from '../src/moves';

/** The positions of the main line of `moves`, from `fen` or the start of a game. */
function line(moves: string, fen?: string): string[] {
  const game = parseGame((fen ? `[SetUp "1"]\n[FEN "${fen}"]\n\n` : '') + moves + ' *')!;
  const fens = [];
  for (let n: MoveNode | undefined = game.root; n; n = n.children[0]) fens.push(n.fen);
  return fens;
}

describe('the captured pieces', () => {
  it('are none at the start, whatever is missing there', () => {
    expect(materialOf(line('1. e4').slice(0, 1), 'white')).toEqual({ taken: [], ahead: 0 });
    const odds = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNB1KBNR w KQkq - 0 1';
    expect(materialOf(line('1. e4', odds), 'black')).toEqual({ taken: [], ahead: 9 });
  });

  it('are what each side took, and only the side ahead has a lead', () => {
    const fens = line('1. e4 d5 2. exd5 Qxd5 3. Nc3 e5 4. Nxd5');
    expect(materialOf(fens, 'white')).toEqual({
      taken: [
        ['pawn', 1],
        ['queen', 1],
      ],
      ahead: 9,
    });
    expect(materialOf(fens, 'black')).toEqual({ taken: [['pawn', 1]], ahead: 0 });
    expect(materialOf(fens.slice(0, 5), 'white')).toEqual({ taken: [['pawn', 1]], ahead: 0 }); // two moves earlier
  });

  it('count a pawn taken in passing', () => {
    expect(materialOf(line('1. e4 a6 2. e5 d5 3. exd6'), 'white')).toEqual({ taken: [['pawn', 1]], ahead: 1 });
  });

  it('keep a queen that a promotion puts back, and have no pawn that only promoted', () => {
    const fens = line('1. Qxd8+ Kxd8 2. a8=Q+', '3qk3/P7/8/8/8/8/8/3QK3 w - - 0 1');
    expect(materialOf(fens, 'white')).toEqual({ taken: [['queen', 1]], ahead: 9 });
    expect(materialOf(fens, 'black')).toEqual({ taken: [['queen', 1]], ahead: 0 });
  });

  it('have what is captured by a promoting pawn, and a promoted piece as it stood', () => {
    const fens = line('1. axb8=Q+ Rxb8', 'rn2k3/P7/8/8/8/8/8/4K3 w - - 0 1');
    expect(materialOf(fens, 'white')).toEqual({ taken: [['knight', 1]], ahead: 0 });
    expect(materialOf(fens, 'black')).toEqual({ taken: [['queen', 1]], ahead: 5 });
  });
});
