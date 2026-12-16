// Stockfish and Maia-3 in the card itself, for Anki clients that have no add-on (AnkiDroid). Both run from files in
// the collection's media. They only look: nothing here can change the note.
import { Chess } from 'chessops/chess';
import { parseFen } from 'chessops/fen';
import type { LiveMove } from '../arrows';
import { judge, likely, Line, Policy } from './judge';
import { encode, legalMoves, outcomeOf, policyOf } from './maia';

const FILES = {
  stockfish: '_krg_stockfish.js',
  ort: '_krg_ort.js',
  ortModule: '_krg_ort.mjs',
  ortWasm: '_krg_ort.wasm',
  maia: '_krg_maia3.onnx',
};
const MAX_DEPTH = 24; // a phone's battery is the limit
const SETTLE = 10;
const GAP = 5;
const REPLY_DEPTH = 11;

export interface Listener {
  live(depth: number, moves: LiveMove[], wdl: number | null): void;
  replies(moves: LiveMove[]): void;
  status(text: string): void;
}

interface Position {
  /** FENs up to the position, oldest first, the position itself last. */
  fens: string[];
  ratings: { white: number; black: number };
  /** Whether it is the opponent's turn. */
  theirs: boolean;
}

/** Stockfish in a worker, one search at a time. */
class Stockfish {
  private readonly worker: Worker;
  private onLine: (line: string) => void = () => {};
  private queue: Promise<void> = Promise.resolve();

  constructor(onError: (message: string) => void) {
    this.worker = new Worker(new URL(FILES.stockfish + '#_krg_stockfish.wasm', document.baseURI).href);
    this.worker.onmessage = e => this.onLine(String(e.data));
    this.worker.onerror = e => onError(e.message || 'Stockfish did not start');
    this.worker.postMessage('uci');
  }

  stop(): void {
    this.worker.postMessage('stop');
  }

  /** Search `fen` until Stockfish says bestmove. `onDepth` gets the lines of each completed depth, best first, and
   * returns false to end the search. */
  search(fen: string, lines: number, depth: number, onDepth: (depth: number, lines: Line[]) => boolean): Promise<void> {
    const run = () =>
      new Promise<void>(done => {
        const white = fen.split(' ')[1] === 'w';
        let found: Line[] = [];
        let at = 0;
        let stopped = false;
        this.onLine = text => {
          if (text.startsWith('bestmove')) return done();
          if (stopped || !text.startsWith('info ') || / (lowerbound|upperbound)/.test(text)) return;
          const m = /\bdepth (\d+).*?\bmultipv (\d+) score (cp|mate) (-?\d+).*? pv (\S+)/.exec(text);
          if (!m) return;
          const d = +m[1];
          if (d !== at) {
            at = d;
            found = [];
          }
          const value = +m[4] * (white ? 1 : -1);
          found[+m[2] - 1] = { uci: m[5], cp: m[3] === 'cp' ? value : null, mate: m[3] === 'mate' ? value : null };
          if (found.filter(x => x).length === lines && !onDepth(d, found.slice())) {
            stopped = true;
            this.stop();
          }
        };
        this.worker.postMessage('setoption name MultiPV value ' + lines);
        this.worker.postMessage('position fen ' + fen);
        this.worker.postMessage('go depth ' + depth);
      });
    this.queue = this.queue.then(run);
    return this.queue;
  }

  close(): void {
    this.worker.terminate();
  }
}

/* eslint-disable @typescript-eslint/no-explicit-any */
class Maia {
  private constructor(
    private readonly ort: any,
    private readonly session: any,
  ) {}

  static async load(): Promise<Maia> {
    const url = (name: string) => new URL(name, document.baseURI).href;
    const w = window as any;
    if (!w.ort)
      await new Promise<void>((ok, fail) => {
        const s = document.createElement('script');
        s.src = FILES.ort;
        s.onload = () => ok();
        s.onerror = () => fail(new Error(FILES.ort + ' could not be loaded'));
        document.head.appendChild(s);
      });
    const ort = w.ort;
    ort.env.wasm.numThreads = 1;
    ort.env.wasm.wasmPaths = { mjs: url(FILES.ortModule), wasm: url(FILES.ortWasm) };
    return new Maia(ort, await ort.InferenceSession.create(url(FILES.maia), { executionProviders: ['wasm'] }));
  }

  async ask(p: Position): Promise<{ policy: Policy; wdl: number }> {
    const fen = p.fens[p.fens.length - 1];
    const black = fen.split(' ')[1] === 'b';
    const elo = (n: number) => new this.ort.Tensor('int64', BigInt64Array.from([BigInt(n)]), [1]);
    const out = await this.session.run({
      tokens: new this.ort.Tensor('float32', encode(p.fens), [1, 64, 96]),
      self_elo: elo(black ? p.ratings.black : p.ratings.white),
      oppo_elo: elo(black ? p.ratings.white : p.ratings.black),
    });
    return { policy: policyOf(out.logits_move.data, fen), wdl: outcomeOf(out.logits_value.data, fen) };
  }
}

let stockfish: Stockfish | undefined;
let maia: Promise<Maia> | undefined;
let generation = 0;
let listener: Listener | undefined;

/** Analyse `p`, telling `to` what is found, until the next `look` or `stop`. */
export async function look(p: Position, to: Listener): Promise<void> {
  const mine = ++generation;
  listener = to;
  const current = () => mine === generation;
  const fail = (e: unknown) => {
    if (current()) to.status('Stockfish or Maia-3 stopped: ' + (e instanceof Error ? e.message : String(e)));
  };
  if (!stockfish)
    stockfish = new Stockfish(message => {
      listener?.status('Stockfish stopped: ' + message);
      stockfish?.close();
      stockfish = undefined;
    });
  else stockfish.stop();
  const sf = stockfish;
  const fen = p.fens[p.fens.length - 1];
  const legal = legalMoves(fen).length;
  if (!legal) return to.status('');
  const white = fen.split(' ')[1] === 'w';
  let policy: Policy = [];
  let wdl: number | null = null;
  try {
    if (!maia) {
      to.status('Loading Maia-3…');
      maia = Maia.load();
      maia.catch(() => (maia = undefined));
    }
    ({ policy, wdl } = await (await maia).ask(p));
  } catch (e) {
    fail(e);
  }
  if (!current()) return;
  to.status('Loading Stockfish…');
  // Stockfish writes castling as e1g1, the card as e1h1.
  const written = new Map(legalMoves(fen).map(m => [m.standard, m.uci]));
  const asCard = (lines: Line[]) => lines.map(l => ({ ...l, uci: written.get(l.uci) || l.uci }));
  try {
    if (p.theirs && policy.length) {
      let all: Line[] = [];
      await sf.search(fen, legal, REPLY_DEPTH, (_d, lines) => {
        all = asCard(lines);
        return current();
      });
      if (!current()) return;
      const shown = new Set(likely(policy));
      to.replies(judge(all, legal, white, policy).filter(m => shown.has(m.uci)));
    }
    let lines = Math.min(2, legal);
    let reported = 0;
    for (;;) {
      let wider = false;
      await sf.search(fen, lines, MAX_DEPTH, (depth, raw) => {
        if (!current()) return false;
        const found = asCard(raw);
        if (depth >= SETTLE && lines < legal && needsMore(found, white)) {
          wider = true;
          return false;
        }
        if (depth >= reported) {
          reported = depth;
          to.live(depth, judge(found, legal, white, policy), wdl);
        }
        return true;
      });
      if (!wider || !current()) return;
      lines++;
    }
  } catch (e) {
    fail(e);
  }
}

function needsMore(lines: Line[], white: boolean): boolean {
  const best = lines[0];
  const last = lines[lines.length - 1];
  if (best.mate !== null) return last.mate !== null && last.mate > 0 === best.mate > 0;
  return judge([best, last], 99, white, [])[1].info.loss! < GAP;
}

export function stop(): void {
  generation++;
  stockfish?.stop();
}

export function isLegal(fen: string): boolean {
  return Chess.fromSetup(parseFen(fen).unwrap()).isOk;
}
