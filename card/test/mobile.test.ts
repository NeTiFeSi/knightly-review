import { afterEach, describe, expect, it, vi } from 'vitest';
import { look } from '../src/mobile/engine';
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

  it('says nothing of Maia-3 when it did not answer', () => {
    const [first] = judge([line('e2e4', 30), line('d2d4', 25)], 20, true, []);
    expect(first.info).toEqual({ sf: 1, loss: 0 });
    const [, second] = judge([line('e2e4', 30), line('d2d4', 25)], 20, true, [['e2e4', 0.6]]);
    expect(second.info).toMatchObject({ maia: 0, p: 0 }); // it did, and does not expect this one
  });

  it('knows an only move', () => {
    expect(judge([line('e2e4', 30), line('d2d4', -300)], 20, true, [['e2e4', 0.6]])[0].nag).toBe(7);
  });

  it('draws Maia-3’s moves up to 80 %', () => {
    expect(
      likely([
        ['a', 0.5],
        ['b', 0.35],
        ['c', 0.1],
      ]),
    ).toEqual(['a', 'b']);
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
    threats(now, free ? [now, now, free, free, free] : [], lines, 20, true, [
      ['d2d4', 0.6],
      ['a2a3', 0.3],
    ]).map(t => [t.uci, t.expected, t.info.gain]);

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

  it('are not what only parries a tactic of the other side', () => {
    const cp = (n: number) => ({ cp: n, mate: null });
    expect(found(cp(-900), [line('e2e4', 20), line('d2d4', 0)], cp(-20))).toEqual([]);
    const win = [line('e2e4', 500), line('d2d4', 0)];
    expect(found(cp(-900), win, cp(-20)).map(t => t[0])).toEqual(['e2e4']);
    expect(found(cp(-900), win, cp(-880)).map(t => t[0])).toEqual(['e2e4', 'd2d4']);
  });

  it('are looked for after a pass, which is not possible in check', () => {
    expect(passed(START)!.split(' ')[1]).toBe('b');
    expect(passed('rnbqkbnr/1pp1pppp/p7/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3')!.split(' ').slice(1, 4)).toEqual([
      'b',
      'KQkq',
      '-',
    ]);
    expect(passed('rnbqkbnr/1pp1pppp/p7/1B1pP3/8/8/PPPP1PPP/RNBQK1NR b KQkq - 1 3')).toBeUndefined();
  });
});

describe('the analysis on the phone', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('goes on, threats and all, when Maia-3 fails', async () => {
    let fen = '';
    let lines = 1;
    class Stockfish {
      onmessage = (_: { data: string }) => {};
      postMessage(text: string) {
        if (text.startsWith('setoption')) lines = +text.split(' ').pop()!;
        if (text.startsWith('position')) fen = text.slice('position fen '.length);
        if (!text.startsWith('go')) return;
        // a pass lets the other side win a lot with its best move only
        const theirs = fen.split(' ')[1] === 'b';
        const moves = legalMoves(fen).slice(0, lines);
        queueMicrotask(() => {
          moves.forEach((m, i) =>
            this.onmessage({
              data: `info depth 11 multipv ${i + 1} score cp ${theirs && !i ? 500 : 0} nodes 1 pv ${m.standard}`,
            }),
          );
          this.onmessage({ data: 'bestmove ' + moves[0].standard });
        });
      }
      terminate() {}
    }
    const run = vi.fn().mockRejectedValue(new Error('out of memory'));
    vi.stubGlobal('Worker', Stockfish);
    vi.stubGlobal('document', { baseURI: 'http://card/' });
    vi.stubGlobal('window', {
      ort: { env: { wasm: {} }, Tensor: class {}, InferenceSession: { create: async () => ({ run }) } },
    });
    const seen = { live: vi.fn(), replies: vi.fn(), threats: vi.fn(), status: vi.fn(), noMaia: vi.fn() };
    await look({ fens: [START], ratings: { white: 1500, black: 1500 }, theirs: false, threats: true }, seen);
    expect(run).toHaveBeenCalledTimes(2);
    expect(seen.noMaia).toHaveBeenCalledWith('out of memory');
    expect(seen.threats.mock.calls[0][0]).toHaveLength(1);
    expect(seen.live).toHaveBeenCalled();
  });

  it('ends with the error when Stockfish fails while Maia-3 loads, and starts another the next time', async () => {
    vi.resetModules(); // no Stockfish and no Maia-3 yet
    const engine = await import('../src/mobile/engine');
    const workers: Broken[] = [];
    class Broken {
      onerror = (_: { message?: string }) => {};
      postMessage = vi.fn();
      terminate = vi.fn();
      constructor() {
        workers.push(this);
      }
    }
    vi.stubGlobal('Worker', Broken);
    vi.stubGlobal('document', { baseURI: 'http://card/' });
    const create = async () => {
      workers[workers.length - 1].onerror({});
      throw new Error('no such file');
    };
    vi.stubGlobal('window', { ort: { env: { wasm: {} }, InferenceSession: { create } } });
    const seen = { live: vi.fn(), replies: vi.fn(), threats: vi.fn(), status: vi.fn(), noMaia: vi.fn() };
    const position = { fens: [START], ratings: { white: 1500, black: 1500 }, theirs: false };
    for (const n of [1, 2]) {
      await engine.look(position, seen);
      expect(seen.noMaia).toHaveBeenLastCalledWith('no such file');
      expect(seen.status).toHaveBeenLastCalledWith('Stockfish stopped: Stockfish did not start');
      expect(workers).toHaveLength(n);
      expect(workers[n - 1].terminate).toHaveBeenCalled();
    }
  });

  it('tells a game being played at once when Stockfish fails', async () => {
    vi.resetModules();
    const engine = await import('../src/mobile/engine');
    let worker: { onerror: (e: { message: string }) => void };
    class Broken {
      onerror = (_: { message: string }) => {};
      postMessage(text: string) {
        if (text.startsWith('go')) queueMicrotask(() => worker.onerror({ message: 'out of memory' }));
      }
      terminate() {}
      constructor() {
        worker = this;
      }
    }
    vi.stubGlobal('Worker', Broken);
    vi.stubGlobal('document', { baseURI: 'http://card/' });
    const run = async () => ({ logits_move: { data: new Float32Array(4352) }, logits_value: { data: [0, 0, 0] } });
    vi.stubGlobal('window', {
      ort: { env: { wasm: {} }, Tensor: class {}, InferenceSession: { create: async () => ({ run }) } },
    });
    await expect(engine.assess([START], { white: 1500, black: 1500 })).rejects.toThrow('out of memory');
  });

  it('does not wait without end for a Stockfish that says nothing, nor lets it stop the next one', async () => {
    vi.resetModules();
    vi.useFakeTimers();
    try {
      const engine = await import('../src/mobile/engine');
      const workers: Silent[] = [];
      class Silent {
        onerror = (_: { message: string }) => {};
        postMessage = vi.fn();
        terminate = vi.fn();
        constructor() {
          workers.push(this);
        }
      }
      vi.stubGlobal('Worker', Silent);
      vi.stubGlobal('document', { baseURI: 'http://card/' });
      const create = () => Promise.reject(new Error('no such file'));
      vi.stubGlobal('window', { ort: { env: { wasm: {} }, InferenceSession: { create } } });
      const seen = { live: vi.fn(), replies: vi.fn(), threats: vi.fn(), status: vi.fn(), noMaia: vi.fn() };
      const position = { fens: [START], ratings: { white: 1500, black: 1500 }, theirs: false };
      const first = engine.look(position, seen);
      await vi.advanceTimersByTimeAsync(30000);
      await first;
      expect(seen.status).toHaveBeenLastCalledWith('Stockfish stopped: Stockfish did not start');
      void engine.look(position, seen);
      workers[0].onerror({ message: 'late' });
      expect(workers[1].terminate).not.toHaveBeenCalled();
      engine.stop();
      expect(workers[1].postMessage).toHaveBeenLastCalledWith('stop');
    } finally {
      vi.useRealTimers();
    }
  });

  it('starts Stockfish in the worker, where what fails in a promise is an error', async () => {
    vi.resetModules();
    const listen = vi.fn();
    const load = vi.fn();
    vi.stubGlobal('self', { addEventListener: listen });
    vi.stubGlobal('importScripts', load);
    await import('../src/mobile/engine');
    expect(load).toHaveBeenCalledWith('_krg_stockfish.js');
    const [event, handler] = listen.mock.calls[0];
    expect(event).toBe('unhandledrejection');
    expect(() => handler({ reason: new Error('unreachable') })).toThrow('unreachable');
  });
});
