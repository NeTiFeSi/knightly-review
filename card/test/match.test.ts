import { describe, expect, it } from 'vitest';
import { parseUci } from 'chessops/util';
import { parseGame } from '../src/moves';
import { choose, Match, pauses, thinkingTime } from '../src/match';
import { judge } from '../src/mobile/judge';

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
    const policy: [string, number][] = [
      ['e7e5', 0.6],
      ['c7c5', 0.4],
    ];
    expect(choose(policy, 0.59)).toEqual(parseUci('e7e5'));
    expect(choose(policy, 0.61)).toEqual(parseUci('c7c5'));
  });

  it('never thinks longer than a fifth of its time', () => {
    expect(thinkingTime(5, 1)).toBeLessThanOrEqual(1);
    expect(thinkingTime(null, 1)).toBe(0.6);
  });
});

describe('taking moves back', () => {
  const as = (color: 'white' | 'black') => {
    const g = game();
    return new Match(g, g.root, color);
  };

  it('takes back the player’s move and the reply, with both clocks', () => {
    const m = as('white');
    play(m, 'e2e4', 'e7e5');
    expect(m.left).toEqual({ white: 187, black: 177 });
    m.takeBack();
    expect(m.plies).toEqual([]);
    expect(m.left).toEqual({ white: 190, black: 180 });
  });

  it('goes back any number of times, to the start', () => {
    const m = as('white');
    play(m, 'e2e4', 'e7e5', 'g1f3', 'b8c6');
    m.takeBack();
    expect(m.plies.map(p => p.uci)).toEqual(['e2e4', 'e7e5']);
    m.takeBack();
    expect(m.plies).toEqual([]);
    expect(m.canTakeBack).toBe(false);
    expect(m.left).toEqual({ white: 190, black: 180 });
  });

  it('takes back just the move while paused on it', () => {
    const m = as('white');
    play(m, 'e2e4', 'e7e5', 'g1f3');
    m.takeBack();
    expect(m.plies.map(p => p.uci)).toEqual(['e2e4', 'e7e5']);
    expect(m.left).toEqual({ white: 187, black: 177 });
  });

  it('has nothing to take back when only Maia-3 has moved', () => {
    const m = as('black');
    play(m, 'e2e4');
    expect(m.canTakeBack).toBe(false);
    m.takeBack();
    expect(m.plies.map(p => p.uci)).toEqual(['e2e4']);
    play(m, 'e7e5');
    expect(m.canTakeBack).toBe(true);
    m.takeBack();
    expect(m.plies.map(p => p.uci)).toEqual(['e2e4']);
  });
});

describe('taking back the end of a game', () => {
  const as = (color: 'white' | 'black') => {
    const g = game();
    return new Match(g, g.root, color);
  };

  it('undoes a mate by Maia-3 and a mate or draw by the player', () => {
    const lost = as('white');
    play(lost, 'f2f3', 'e7e5', 'g2g4', 'd8h4');
    expect(lost.canTakeBack).toBe(true);
    lost.takeBack();
    expect(lost.plies.map(p => p.uci)).toEqual(['f2f3', 'e7e5']);
    expect(lost.over()).toBe('');
    const drawn = as('black');
    play(drawn, 'g1f3', 'g8f6', 'f3g1', 'f6g8', 'g1f3', 'g8f6', 'f3g1', 'f6g8');
    expect(drawn.over()).toBe('Draw: threefold repetition.');
    drawn.takeBack();
    expect(drawn.plies).toHaveLength(7);
    expect(drawn.over()).toBe('');
  });

  it('undoes running out of time, with the clocks', () => {
    const m = as('white');
    play(m, 'e2e4', 'e7e5');
    m.flagged = true;
    m.takeBack();
    expect(m.over()).toBe('');
    expect(m.left).toEqual({ white: 190, black: 180 });
  });

  it('gives back the time of a turn that ended the game', () => {
    const m = as('white');
    play(m, 'e2e4', 'e7e5');
    m.spend(200);
    expect(m.left).toEqual({ white: 0, black: 177 });
    m.takeBack();
    expect(m.left).toEqual({ white: 190, black: 180 });
  });

  it('does not undo a resignation', () => {
    const m = as('white');
    play(m, 'e2e4', 'e7e5');
    m.resigned = true;
    expect(m.canTakeBack).toBe(false);
    m.takeBack();
    expect(m.plies).toHaveLength(2);
    expect(m.over()).toBe('You resigned.');
  });
});

describe('the pause', () => {
  const line = (uci: string, mate: number | null, cp: number | null = null) => ({ uci, cp, mate });
  const lossOf = (lines: ReturnType<typeof line>[], uci: string) =>
    judge(lines, lines.length, true, []).find(m => m.uci === uci)!.info.loss;

  it('pauses at 20 points', () => {
    expect(pauses(19.9)).toBe(false);
    expect(pauses(20)).toBe(true);
    expect(pauses(undefined)).toBe(false);
  });

  it('does not pause for a slower mate', () => {
    const lines = [line('a', 2), line('b', 6)];
    const moves = judge(lines, 2, true, []);
    expect(moves[1].nag).toBe(6);
    expect(pauses(moves[1].info.loss)).toBe(false);
  });

  it('does not pause for a forced mate given up while still winning', () => {
    const lines = [line('a', 3), line('b', null, 800)];
    const moves = judge(lines, 2, true, []);
    expect(moves[1].nag).toBe(2);
    expect(pauses(lossOf(lines, 'b'))).toBe(false);
  });

  it('pauses for a blunder', () => {
    const lines = [line('a', null, 300), line('b', null, -300)];
    expect(pauses(lossOf(lines, 'b'))).toBe(true);
  });
});
