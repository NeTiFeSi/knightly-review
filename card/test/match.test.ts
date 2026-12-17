import { describe, expect, it } from 'vitest';
import { parseUci } from 'chessops/util';
import { parseGame } from '../src/moves';
import { choose, Match, thinkingTime } from '../src/match';

const game = (tc = '180+2') => parseGame(`[TimeControl "${tc}"]\n\n1. e4 e5 2. Nf3 Nc6 *`)!;
const play = (m: Match, ...moves: string[]) => moves.forEach(u => m.push(parseUci(u)!, 5));

describe('a game against Maia-3', () => {
  const start = (tc?: string) => {
    const g = game(tc);
    return new Match(g, g.root, 'white');
  };

  it('runs the clocks of the game, with a bonus for the first move', () => {
    const m = start();
    expect(m.left).toEqual({ white: 190, black: 180 });
    play(m, 'e2e4');
    expect(m.left).toEqual({ white: 187, black: 180 });
  });

  it('has no clocks without a time control', () => {
    expect(start('-').left).toBeNull();
  });

  it('gives the time back with the move', () => {
    const m = start();
    play(m, 'f2f3');
    m.takeBack();
    expect(m.left).toEqual({ white: 190, black: 180 });
    expect(m.plies).toEqual([]);
  });

  it('knows a mate', () => {
    const m = start();
    play(m, 'f2f3', 'e7e5', 'g2g4', 'd8h4');
    expect(m.over()).toBe('Checkmate. Maia-3 won.');
  });

  it('knows a repetition', () => {
    const m = start();
    play(m, 'g1f3', 'g8f6', 'f3g1', 'f6g8', 'g1f3', 'g8f6', 'f3g1');
    expect(m.over()).toBe('');
    play(m, 'f6g8');
    expect(m.over()).toBe('Draw: threefold repetition.');
  });

  it('draws Maia-3’s move from the policy', () => {
    const policy: [string, number][] = [['e7e5', 0.6], ['c7c5', 0.4]];
    expect(choose(policy, 0.59)).toEqual(parseUci('e7e5'));
    expect(choose(policy, 0.61)).toEqual(parseUci('c7c5'));
  });

  it('never thinks longer than a fifth of its time', () => {
    expect(thinkingTime(5, 1)).toBeLessThanOrEqual(1);
    expect(thinkingTime(null, 1)).toBe(0.6);
  });
});
