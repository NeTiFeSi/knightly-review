import { describe, expect, it } from 'vitest';
import { childFor, parseGames, positionOf, KNode } from '../src/pgn';
import { DECIDED, Engines, PlayOut, replayLine, lineUcis, Step } from '../src/playout';
import { makeUci } from 'chessops/util';
import { mv } from './helpers';

// After 1. e4 e5 2. Nf3: the user (White) played Nf3 as the puzzle's first move; Black (Maia) is to move.
const first = (pgn = '1. e4 e5 2. Nf3 *'): KNode => {
  let n = parseGames(pgn)[0].root;
  while (n.children.length) n = n.children[0];
  return n;
};

/**
 * Engines whose answers come from scripts: lite's score for the side to move, Maia's move and value. Like
 * Stockfish, the judge has no WDL to give where the side to move has no legal move (mate, stalemate).
 */
function fake(judge: (fen: string, i: number) => number, maiaWin = 0.5, pick?: (fen: string) => string): Engines & { judged: string[] } {
  const judged: string[] = [];
  return {
    judged,
    judge: async fen => {
      if (![...positionOf({ fen } as KNode).allDests()].some(([, tos]) => tos.nonEmpty())) throw new Error('Stockfish lite gave no WDL');
      return judge(fen, judged.push(fen) - 1);
    },
    maia: async fen => {
      const pos = positionOf({ fen } as KNode);
      const legal = [...pos.allDests()].flatMap(([from, tos]) => [...tos].map(to => makeUci({ from, to })));
      return { uci: pick ? pick(fen) : legal.sort()[0], win: maiaWin };
    },
  };
}

/** The user's score at a FEN: the judge reports for the side to move. */
const forUser = (user: number) => (fen: string) => (fen.split(' ')[1] === 'w' ? user : 1 - user);

const slipOf = (s: Step) => (s.kind === 'reply' ? s.slip : undefined);

const make = (engines: Engines, moves = 4, range = 0.1) =>
  new PlayOut(first(), { engines, range, moves, userElo: 1500, opponentElo: 1500 });

/** A legal user move at `p.cur` (the first in UCI order). */
function anyMove(p: PlayOut) {
  const pos = positionOf(p.cur);
  const ucis = [...pos.allDests()].flatMap(([from, tos]) => [...tos].map(to => makeUci({ from, to }))).sort();
  return mv(p.cur, ucis[0]);
}

describe('PlayOut', () => {
  it('ends solved after the target number of moves when the advantage holds', async () => {
    const p = make(fake(forUser(0.6)), 3);
    expect((await p.begin()).kind).toBe('reply');
    expect((await p.play(anyMove(p))).kind).toBe('reply');
    const s = await p.play(anyMove(p));
    expect(s).toMatchObject({ kind: 'end', end: { status: 'solved', why: 'length' } });
    expect(p.played).toBe(3);
  });

  it('forgives one judgement below the range, and fails on two in a row', async () => {
    let user = 0.6;
    const seen = new Map<string, number>(); // a position keeps its score, as with an engine
    const p = make(fake(fen => seen.get(fen) ?? seen.set(fen, forUser(user)(fen)).get(fen)!), 10);
    await p.begin();
    user = 0.4; // 20 pp below the best
    expect((await p.play(anyMove(p))).kind).toBe('reply');
    expect(p.strikes).toBe(1);
    const s = await p.play(anyMove(p));
    expect(s).toMatchObject({ kind: 'end', end: { status: 'failed', why: 'lost' } });
  });

  /** `shallow` and `deep`: the user's score by a move's search and by the second look before failing. */
  const twoDepths = (shallow: (fen: string) => number, deep: (fen: string) => number): Engines => ({
    ...fake(() => 0.5),
    judge: async (fen, nodes) => forUser((nodes ? deep : shallow)(fen))(fen),
  });

  it('plays on when the second look finds no advantage lost', async () => {
    let user = 0.6;
    const p = make(twoDepths(() => user, () => 0.6), 10);
    await p.begin();
    user = 0.4;
    await p.play(anyMove(p));
    expect((await p.play(anyMove(p))).kind).toBe('reply');
    expect(p.strikes).toBe(0);
  });

  it('shows no hint for a miss the second look cleared', async () => {
    let user = 0.6;
    const base = fake(() => 0.5);
    const engines: Engines = {
      ...base,
      judge: async (fen, nodes) => ({ score: forUser(nodes ? 0.6 : user)(fen), best: 'h2h3' }),
    };
    const p = make(engines, 10);
    await p.begin();
    user = 0.4;
    await p.play(anyMove(p));
    const s = await p.play(anyMove(p));
    expect(p.strikes).toBe(0);
    expect(slipOf(s)).toBeUndefined();
  });

  it('drops a false best on the second look', async () => {
    let user = 0.9; // the short search overrates the start
    const p = make(twoDepths(() => user, () => 0.5), 10);
    await p.begin();
    user = 0.5;
    await p.play(anyMove(p));
    expect((await p.play(anyMove(p))).kind).toBe('reply');
    expect(p.best).toBe(0.5);
  });

  it('keeps one strike when the second look confirms only the last miss', async () => {
    let user = 0.6;
    // the second look finds the first miss fine and the second one lost
    const lost = new Set<string>();
    const p = make(twoDepths(() => user, fen => (lost.has(fen) ? 0.4 : 0.6)), 10);
    await p.begin();
    user = 0.4;
    await p.play(anyMove(p));
    const move = anyMove(p);
    lost.add(childFor(p.cur, move).fen);
    expect((await p.play(move)).kind).toBe('reply');
    expect(p.strikes).toBe(1);
    const next = anyMove(p);
    lost.add(childFor(p.cur, next).fen);
    expect((await p.play(next)).kind).toBe('end');
  });

  it('shows the move that kept the advantage on a slip, as a hint', async () => {
    let user = 0.6;
    const base = fake(fen => forUser(user)(fen));
    // lite's best move for the side to move: the last legal move in UCI order (anyMove plays the first)
    const engines: Engines = {
      ...base,
      judge: async fen => {
        const score = (await base.judge(fen)) as number;
        const pos = positionOf({ fen } as KNode);
        const ucis = [...pos.allDests()].flatMap(([from, tos]) => [...tos].map(to => makeUci({ from, to }))).sort();
        return { score, best: ucis[ucis.length - 1] };
      },
    };
    const p = make(engines, 10);
    await p.begin();
    const at = p.cur;
    user = 0.4;
    const s = await p.play(anyMove(p));
    expect(s.kind).toBe('reply');
    expect(slipOf(s)).toMatchObject({ at, was: 0.6, now: 0.4 });
    expect(slipOf(s)!.best).not.toBe(slipOf(s)!.played.uci);
    expect(p.slips).toHaveLength(1);
    user = 0.58; // back within the range: no hint
    expect(slipOf(await p.play(anyMove(p)))).toBeUndefined();
  });

  it('reads lite\'s castling as the board writes it, king takes rook', async () => {
    // White to castle: lite says e1g1, the board's move (and node.uci) is e1h1
    const start = first('1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. d3 *'); // Black (the opponent) to move
    let user = 0.6;
    const base = fake(fen => forUser(user)(fen), 0.5, fen => (fen.startsWith('r1bqk1nr') ? 'g8f6' : 'a7a6'));
    const engines: Engines = {
      ...base,
      judge: async fen => ({ score: (await base.judge(fen)) as number, best: fen.split(' ')[1] === 'w' ? 'e1g1' : undefined }),
    };
    const p = new PlayOut(start, { engines, range: 0.1, moves: 10, userElo: 1500, opponentElo: 1500 });
    await p.begin();
    user = 0.4;
    const s = await p.play(mv(p.cur, 'h2h3'));
    expect(slipOf(s)!.best).toBe('e1h1');
  });

  it('shows no hint when the reply had cost the advantage already, and the move made it no worse', async () => {
    // lite: 0.6 for the user after the first move, 0.4 from the reply on
    const base = fake((fen, i) => forUser(i === 0 ? 0.6 : 0.4)(fen));
    const engines: Engines = { ...base, judge: async fen => ({ score: (await base.judge(fen)) as number, best: 'h2h3' }) };
    const p = make(engines, 10);
    await p.begin();
    expect(p.best).toBeCloseTo(0.6);
    const s = await p.play(anyMove(p)); // a miss (0.2 below the best), but from 0.4 to 0.4
    expect(p.strikes).toBe(1);
    expect(slipOf(s)).toBeUndefined();
  });

  it('counts no hint for a slip the card never showed (the play-out ended with the reply)', async () => {
    let user = 0.6;
    const base = fake(fen => forUser(user)(fen));
    const engines: Engines = { ...base, judge: async fen => ({ score: (await base.judge(fen)) as number, best: 'h2h3' }) };
    const p = make(engines, 10);
    await p.begin();
    user = 0.4;
    engines.maia = async () => {
      throw new Error('Maia-3 stopped');
    };
    await expect(p.play(anyMove(p))).rejects.toThrow('stopped');
    expect(p.slips).toHaveLength(0);
  });

  it('shows no move on a slip with hints off', async () => {
    let user = 0.6;
    const base = fake(fen => forUser(user)(fen));
    const engines: Engines = { ...base, judge: async fen => ({ score: (await base.judge(fen)) as number, best: 'h2h3' }) };
    const p = new PlayOut(first(), { engines, range: 0.1, moves: 10, userElo: 1500, opponentElo: 1500, hints: false });
    await p.begin();
    user = 0.4;
    expect(slipOf(await p.play(anyMove(p)))).toBeUndefined();
    expect(p.strikes).toBe(1);
  });

  it('shows no move on a slip when the engines give none', async () => {
    let user = 0.6;
    const p = make(fake(fen => forUser(user)(fen)), 10);
    await p.begin();
    user = 0.4;
    expect(slipOf(await p.play(anyMove(p)))).toBeUndefined();
    expect(p.slips).toHaveLength(0);
  });

  it('clears the miss when the next move is back within the range', async () => {
    let user = 0.6;
    const p = make(fake(fen => forUser(user)(fen)), 10);
    await p.begin();
    user = 0.4;
    await p.play(anyMove(p));
    user = 0.58;
    expect((await p.play(anyMove(p))).kind).toBe('reply');
    expect(p.strikes).toBe(0);
  });

  it('plays one more move rather than end on a miss at the target length', async () => {
    let user = 0.6;
    const p = make(fake(fen => forUser(user)(fen)), 2);
    await p.begin();
    user = 0.4;
    expect((await p.play(anyMove(p))).kind).toBe('reply');
    user = 0.6;
    expect(await p.play(anyMove(p))).toMatchObject({ kind: 'end', end: { status: 'solved', why: 'length' } });
  });

  it('ends as decided when Maia-3 gives the user at least DECIDED', async () => {
    const p = make(fake(forUser(0.7), 1 - DECIDED - 0.01));
    const s = await p.begin();
    expect(s).toMatchObject({ kind: 'end', end: { status: 'solved', why: 'decided' } });
    expect(s.kind === 'end' && s.end.maia).toBeGreaterThanOrEqual(DECIDED);
  });

  it('raises the bar after a gift: the user has to keep the new advantage', async () => {
    // lite: 0.5 after the user's moves, but 0.9 for the user right after Maia's reply (a gift)
    const p = make(fake(fen => (fen.split(' ')[1] === 'w' ? 0.9 : 0.5)), 10);
    await p.begin();
    expect(p.best).toBeCloseTo(0.9);
    await p.play(anyMove(p));
    expect(p.strikes).toBe(1);
  });

  it('ends solved when the user mates', async () => {
    // Scholar's mate: 1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6?? — the user plays Qxf7#.
    const pgn = '1. e4 e5 2. Bc4 Nc6 3. Qh5 *';
    const p = new PlayOut(first(pgn), {
      engines: fake(forUser(0.6), 0.5, () => 'g8f6'),
      range: 0.1,
      moves: 10,
      userElo: 1500,
      opponentElo: 1500,
    });
    await p.begin();
    expect(await p.play(mv(p.cur, 'h5f7'))).toMatchObject({ kind: 'end', end: { status: 'solved', why: 'mate' } });
  });

  it("ends solved when the puzzle's first move is itself mate", async () => {
    const p = new PlayOut(first('1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# *'), {
      engines: fake(forUser(0.6)),
      range: 0.1,
      moves: 10,
      userElo: 1500,
      opponentElo: 1500,
    });
    expect(await p.begin()).toMatchObject({ kind: 'end', end: { status: 'solved', why: 'mate' } });
  });

  it('ends failed when Maia-3 mates the user', async () => {
    // Fool's mate: the user (White) played 2. g4??; Maia answers Qh4#.
    const p = new PlayOut(first('1. f3 e5 2. g4 *'), {
      engines: fake(forUser(0.6), 0.5, () => 'd8h4'),
      range: 0.1,
      moves: 10,
      userElo: 1500,
      opponentElo: 1500,
    });
    const s = await p.begin();
    expect(s).toMatchObject({ kind: 'end', end: { status: 'failed', why: 'mated' } });
    expect(s.kind === 'end' && s.reply && s.reply.uci).toBe('d8h4');
  });

  it('ends solved, not failed, when the engines stop mid-play', async () => {
    const p = make(fake(forUser(0.6)), 10);
    await p.begin();
    p.strikes = 1; // even after a slip: the engines' failure is not the user's
    expect(p.stop()).toMatchObject({ status: 'solved', why: 'error' });
    expect(p.status).toBe('solved');
  });

  it('a line rebuilt from its UCI moves has the same nodes and ids', async () => {
    const p = make(fake(forUser(0.6)), 3);
    await p.begin();
    await p.play(anyMove(p));
    const back = replayLine(first(), lineUcis(p));
    expect(back.map(n => n.id)).toEqual(p.line.map(n => n.id));
    expect(back.every(n => n.live)).toBe(true);
  });
});
