import { describe, expect, it } from 'vitest';
import { parseUci } from 'chessops/util';
import { answers, check, mistakeAt, parseGame } from '../src/game/moves';

const PGN = `[White "me"]
[Black "you"]
[Result "*"]

1. e4 $1 { [%eval 0.3] } e5 2. Qh5 $2 { Loses 12% (54% → 42%). Best was Nf3 (54%). [%eval -0.9] [%clk 0:02:59] }
( 2. Nf3 $1 { [%eval 0.3] } Nc6 { Played by 61% at 1400. [%eval 0.3] } )
( 2. Nc3 $7 { [%eval 0.2] } )
( 2. d4 $3 ) ( 2. Bc4 $5 ) ( 2. a3 )
2... Nc6 *`;

const game = parseGame(PGN)!;
const mistake = mistakeAt(game, 3)!;

describe('the annotated game', () => {
  it('finds the mistake by its ply', () => {
    expect(mistake.san).toBe('Qh5');
    expect(mistake.parent!.turn).toBe('white');
  });

  it('has no mistake past the end of the game', () => {
    expect(mistakeAt(game, 99)).toBeUndefined();
    expect(mistakeAt(game, 0)).toBeUndefined();
  });

  it('reads evals and comments without their commands', () => {
    expect(mistake.comment).toBe('Loses 12% (54% → 42%). Best was Nf3 (54%).');
    expect(mistake.eval).toEqual({ pawns: -0.9, depth: undefined });
  });

  it('keeps the lines under a variation', () => {
    const nf3 = mistake.parent!.children[1];
    expect(nf3.children[0].san).toBe('Nc6');
    expect(nf3.children[0].comment).toBe('Played by 61% at 1400.');
  });

  it('is nothing for an empty PGN', () => {
    expect(parseGame('')).toBeUndefined();
  });
});

describe('checking a move', () => {
  const verdict = (uci: string) => check(mistake, parseUci(uci)!);

  it('accepts every ! move: !, □, !! and !?', () => {
    expect(answers(mistake).map(a => a.san)).toEqual(['Nf3', 'Nc3', 'd4', 'Bc4']);
    for (const uci of ['g1f3', 'b1c3', 'd2d4', 'f1c4']) expect(verdict(uci)).toBe('right');
  });

  it('knows the move from the game', () => {
    expect(verdict('d1h5')).toBe('played');
  });

  it('refuses an unmarked variation and a move that is not there', () => {
    expect(verdict('a2a3')).toBe('wrong');
    expect(verdict('h2h3')).toBe('wrong');
  });
});
