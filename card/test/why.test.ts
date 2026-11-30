import { describe, expect, it } from 'vitest';
import { parseGames, walkNodes } from '../src/pgn';

describe('[%why] explanations', () => {
  it('reads the why command of a move into its node', () => {
    const pgn = '[Event "t"]\n\n1. e4 {[%why The position turns on space. This move keeps its space.]} e5 *\n';
    const game = parseGames(pgn)[0];
    const e4 = Array.from(walkNodes(game.root)).find(n => n.san === 'e4')!;
    expect(e4.why).toBe('The position turns on space. This move keeps its space.');
    const e5 = Array.from(walkNodes(game.root)).find(n => n.san === 'e5')!;
    expect(e5.why).toBeUndefined();
  });
});
