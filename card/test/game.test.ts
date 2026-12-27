import { describe, expect, it } from 'vitest';
import { parseUci } from 'chessops/util';
import { arrowsAt, labelLines, threatArrows, widthOf } from '../src/arrows';
import { kindOf } from '../src/nags';
import { answers, check, easeOf, fresh, mistakeAt, parseGame, parseInfo, tried } from '../src/moves';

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

describe('the arrows', () => {
  const before = mistake.parent!;
  const sans = (played: string[], live: Parameters<typeof arrowsAt>[3] = []) =>
    arrowsAt(before, mistake, new Set(played), live).map(a => a.uci);

  it('are the accepted moves and the mistake', () => {
    expect(sans([])).toEqual(['d1h5', 'g1f3', 'b1c3', 'd2d4', 'f1c4']);
  });

  it('include what was played during the review', () => {
    expect(sans(['a2a3'])).toContain('a2a3');
    expect(sans(['h2h3'])).toContain('h2h3');
  });

  it('include a move the live search finds good, and no other', () => {
    const move = (uci: string, nag: number) => ({ uci, nag, san: '', cp: 0, mate: null, info: {} });
    const all = sans([], [move('b2b3', 1), move('g2g4', 4)]);
    expect(all).toContain('b2b3');
    expect(all).not.toContain('g2g4');
  });

  it('are both engines’ moves on the opponent’s turn, with Stockfish’s verdicts', () => {
    const move = (uci: string, nag: number, info = {}) => ({ uci, nag, san: '', cp: 0, mate: null, info });
    const node = mistake; // Black to move
    const replies = [move('g8f6', 4, { loss: 40 }), move('d7d6', 0, { loss: 3 })];
    const drawn = arrowsAt(node, mistake, new Set(), [move('b8c6', 1), move('d7d6', 1, { loss: 1 })], replies);
    expect(drawn).toEqual([
      { uci: 'b8c6', nag: 1, info: {}, maia: false, game: true },
      { uci: 'g8f6', nag: 4, info: { loss: 40 }, maia: true },
      { uci: 'd7d6', nag: 1, info: { loss: 1 }, maia: true },
    ]);
  });

  it('of the moves played in the game are known as such, and no others', () => {
    const gameArrows = (node: typeof before) =>
      arrowsAt(node, mistake, new Set(node.children.map(c => c.uci!)), [])
        .filter(a => a.game)
        .map(a => a.uci);
    expect(gameArrows(before)).toEqual(['d1h5']); // the mistake
    expect(gameArrows(game.root)).toEqual(['e2e4']);
    expect(gameArrows(mistake)).toEqual(['b8c6']);
    const variation = before.children[1];
    expect(variation.children[0].uci).toBe('b8c6');
    expect(gameArrows(variation)).toEqual([]);
    expect(gameArrows(mistake.children[0])).toEqual([]); // the end of the game
  });

  it('of moves added after the game are not the game\u2019s', () => {
    const dashed = (g: NonNullable<ReturnType<typeof parseGame>>, ply: number) => {
      let at = g.root;
      while (at.ply < ply) at = at.children[0];
      const own = new Set(at.children.map(c => c.uci!));
      expect(own.size).toBe(1);
      return arrowsAt(at, g.root.children[0], own, []).some(a => a.game);
    };
    // Saved in the file: the game ended where its summary is.
    const saved = parseGame(
      '1. e4 e5 2. Qh5 { Loses 12%. After the game: Loss by resignation, 2 moves (0-1). } Nc6 3. Bc4 *',
    )!;
    expect([0, 1, 2, 3, 4].map(ply => dashed(saved, ply))).toEqual([true, true, true, false, false]);
    // Our note says it before the summary does, and the player's own words do not.
    const last = (moves: string) => parseGame(moves + ' *')!.last;
    expect(last('1. e4 { [%end] } e5 { After the game: Win by resignation, 2 moves (1-0). } 2. Nf3')).toBe(1);
    expect(last('1. e4 e5 { After\nthe game: Draw, 2\nmoves (1/2-1/2). } 2. Nf3')).toBe(2);
    expect(last('1. e4 { After the game: the engine prefers d4 } e5 2. Nf3 Nc6')).toBe(4);
    expect(last('1. e4 { [%clk 0:03:00] } e5 { [%clk 0:03:00] } 2. Nf3')).toBe(3);
    // Added during the review: it ended where it did when the card was opened.
    const opened = parseGame('1. e4 e5 *')!;
    expect(opened.last).toBe(2);
    expect(dashed(parseGame('1. e4 e5 2. Nf3 *', opened.last)!, 2)).toBe(false);
  });

  it('are those of the engines that are switched on, the mistake and what was played', () => {
    const move = (uci: string, nag: number, info = {}) => ({ uci, nag, san: '', cp: 0, mate: null, info });
    const replies = [move('g1f3', 1, { p: 0.5 }), move('h2h4', 6, { p: 0.3 })];
    const shown = (sf: boolean, maia: boolean) =>
      arrowsAt(before, mistake, new Set(['a2a3']), [], replies, { sf, maia }).map(a => a.uci + (a.maia ? ' maia' : ''));
    expect(shown(true, false)).toEqual(['d1h5', 'g1f3', 'b1c3', 'd2d4', 'f1c4', 'a2a3']);
    expect(shown(false, true)).toEqual(['d1h5', 'g1f3 maia', 'a2a3', 'h2h4 maia']);
    expect(shown(true, true)).toEqual(['d1h5', 'g1f3 maia', 'b1c3', 'd2d4', 'f1c4', 'a2a3', 'h2h4 maia']);
    expect(shown(false, false)).toEqual(['d1h5', 'a2a3']);
  });

  it('keep the file’s numbers with its mark on your turn, until the live search has its own', () => {
    const move = (uci: string, nag: number, info: object) => ({ uci, nag, san: '', cp: 0, mate: null, info });
    const node = parseGame('1. e4 $2 { [%kr loss=12 maia=1] } ( 1. d4 $1 { [%kr loss=0.5 sf=2] } ) *')!.root;
    const played = node.children[0];
    const quick = [move('d2d4', 6, { loss: 6, p: 0.4 }), move('e2e4', 6, { loss: 7, p: 0.3 })];
    const at = (live: typeof quick, uci: string) =>
      arrowsAt(node, played, new Set(), live, quick).find(a => a.uci === uci)!;
    expect(at([], 'd2d4')).toMatchObject({ nag: 1, info: { loss: 0.5, sf: 2, p: 0.4 } });
    expect(at([], 'e2e4')).toMatchObject({ nag: 2, info: { loss: 12, maia: 1, p: 0.3 } });
    expect(at([move('d2d4', 1, { loss: 0.2, sf: 1 })], 'd2d4').info).toMatchObject({ loss: 0.2, sf: 1 });
  });

  it('keep the file’s verdict on your turn, and take the search’s for a move it does not mark', () => {
    const move = (uci: string, nag: number) => ({ uci, nag, san: '', cp: 0, mate: null, info: {} });
    const drawn = arrowsAt(before, mistake, new Set(), [move('g1f3', 6), move('h2h4', 1)], [move('h2h4', 6)]);
    expect(drawn.find(a => a.uci === 'g1f3')!.nag).toBe(1);
    expect(drawn.find(a => a.uci === 'h2h4')).toMatchObject({ nag: 1, maia: true });
    // a2a3 is in the file, but without a mark
    expect(arrowsAt(before, mistake, new Set(['a2a3']), [move('a2a3', 1)]).find(a => a.uci === 'a2a3')!.nag).toBe(1);
  });

  it('of the threats follow the engines that are switched on', () => {
    const threat = (uci: string, nag: number, expected: boolean) => ({
      ...{ uci, nag, expected, san: '', cp: 0, mate: null, info: { gain: 17, loss: 0, maia: 1, p: 0.4 } },
    });
    const all = [threat('f3e5', 7, true), threat('d2d4', 2, true), threat('c4f7', 1, false)];
    const shown = (sf: boolean, maia: boolean, threats = true) =>
      threatArrows(all, { sf, maia, threats }).map(a => a.uci + (a.maia ? ' maia' : ''));
    expect(shown(true, true)).toEqual(['f3e5 maia', 'd2d4 maia', 'c4f7']);
    expect(shown(true, false)).toEqual(['f3e5', 'c4f7']);
    expect(shown(false, true)).toEqual(['f3e5 maia', 'd2d4 maia']);
    expect(shown(false, false)).toEqual([]);
    expect(shown(true, true, false)).toEqual([]);
    expect(threatArrows(all, { sf: true, maia: true, threats: true }).every(a => a.threat)).toBe(true);
    const label = (change: object) =>
      labelLines(threatArrows([{ ...all[0], ...change }], { sf: true, maia: true, threats: true })[0])[0];
    expect(label({})).toBe('SF +17%');
    expect(label({ mate: -1, info: { gain: 0 } })).toBe('SF #1');
    expect(label({ info: { gain: 0.9, pawns: 4.4 } })).toBe('SF +4.4 pawns');
  });

  it('are coloured by the mark', () => {
    expect([1, 3, 7, 2, 4, 6, 0].map(kindOf)).toEqual(['good', 'good', 'good', 'bad', 'bad', 'bad', 'neutral']);
  });

  it('are wider for a move that more players make, nearly in proportion', () => {
    expect(widthOf(0.46) / widthOf(0.23)).toBeGreaterThan(1.6);
    expect(widthOf(0.1)).toBeGreaterThan(1.5 * widthOf(0.01));
    expect(widthOf(0)).toBeGreaterThanOrEqual(0.05); // still visible
    expect(widthOf(1)).toBeLessThan(0.35); // leaves the pieces visible
  });

  it('are neither thin nor wide when it is not known who makes the move', () => {
    expect(widthOf(undefined)).toBeGreaterThan(widthOf(0.01));
    expect(widthOf(undefined)).toBeLessThan(widthOf(0.4));
  });

  it('carry both engines\u2019 numbers', () => {
    const info = parseInfo('words [%eval 0.3] [%kr loss=1.3 sf=2 maia=1 p=0.42 wdl=0.55]');
    expect(labelLines({ uci: 'e2e4', nag: 1, info, maia: false })).toEqual(['SF2 −1.3%', 'M1 42%']);
  });
});

describe('the suggested grade', () => {
  const after = (steps: string) => {
    let p = fresh();
    let hint = false;
    for (const s of steps.split(' ').filter(x => x)) {
      if (s === 'hint') {
        hint = true;
        if (!p.found.length) p = { ...p, hinted: true };
      } else p = tried(p, s, s[0] === '+', hint);
    }
    return easeOf(p);
  };
  it.each([
    ['', 1],
    ['-a', 1],
    ['-a +b', 1],
    ['-a hint +b', 1],
    ['hint +b', 2],
    ['hint +b +c', 2],
    ['+b', 3],
    ['+b +b', 3],
    ['+b -a', 3],
    ['+b hint +c', 3],
    ['+b +c', 4],
    ['+b -a +c', 4],
  ])('%s → %i', (steps, ease) => expect(after(steps as string)).toBe(ease));
});
