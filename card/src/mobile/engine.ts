// Stockfish and Maia-3 in the card itself: the analysis on Anki clients that have no add-on (AnkiDroid), and "play from
// here" on all of them. Both run from files in the collection's media. Nothing here can change the note.
import type { Ratings } from '../ratings';
import type { LiveMove, Threat } from '../arrows';
import { judge, likely, Line, Policy, THREAT_LINES, threats } from './judge';
import { encode, legalMoves, outcomeOf, passed, policyOf } from './maia';

const FILES = {
  worker: '_kr_mobile.js', // this file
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
const THREAT_MS = 2000; // for each search for threats, which can take long in a decided position
const START = 30; // seconds until Stockfish's first word: its files may never finish loading
const PLAY_DEPTH = 11; // of the search of every move that marks the moves of a game being played

export interface Listener {
  live(depth: number, moves: LiveMove[], wdl: number | null): void;
  replies(moves: LiveMove[]): void;
  threats(moves: Threat[]): void;
  status(text: string): void;
  /** Maia-3 does not answer, and why. The analysis goes on without it. */
  noMaia(why: string): void;
}

export interface Assessment {
  /** Every legal move, best first, with its mark and evaluation. */
  moves: LiveMove[];
  /** Maia-3's probability for each move, most likely first. */
  policy: Policy;
  /** White's expected score by Maia-3, 0 to 1. */
  wdl: number | null;
}

interface Position {
  /** FENs up to the position, oldest first, the position itself last. */
  fens: string[];
  /** On Lichess's scale (ratings.ts). */
  ratings: Ratings;
  /** Whether it is the opponent's turn: then the likely moves are ranked among all. */
  theirs: boolean;
  /** Whether to look for the threats of the side that is not to move. */
  threats?: boolean;
}

/** Stockfish in a worker, one search at a time. */
class Stockfish {
  private readonly worker: Worker;
  private onLine: (line: string) => void = () => {};
  private queue: Promise<void> = Promise.resolve();
  /** Rejects when the worker fails: a search would wait for its answer without end. */
  private readonly failed: Promise<never>;

  constructor(onError: () => void) {
    this.worker = new Worker(new URL(FILES.worker + '#_krg_stockfish.wasm', document.baseURI).href);
    this.failed = new Promise((_, fail) => {
      const stopped = (message?: string) => {
        clearInterval(timer);
        this.worker.terminate();
        fail(new Error(message || 'Stockfish did not start'));
        onError();
      };
      let left = START;
      // Counted, as a page that was busy or in the background would find the time over before it reads the answer.
      const timer = setInterval(() => --left || stopped(), 1000);
      this.worker.onmessage = e => {
        clearInterval(timer);
        this.onLine(String(e.data));
      };
      this.worker.onerror = e => stopped(e.message);
    });
    this.failed.catch(() => {}); // it may fail between two searches
    this.worker.postMessage('uci');
  }

  stop(): void {
    this.worker.postMessage('stop');
  }

  /** Search `fen` until Stockfish says bestmove. `onDepth` gets the lines of each completed depth, best first, and
   * returns false to end the search. `only`: the moves to search, all without it. `ms`: the most
   * it may take. Rejects when Stockfish fails. */
  search(
    fen: string,
    lines: number,
    depth: number,
    onDepth: (depth: number, lines: Line[]) => boolean,
    only: string[] = [],
    ms = 0,
  ): Promise<void> {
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
        this.worker.postMessage(
          'go depth ' + depth + (ms ? ' movetime ' + ms : '') + (only.length ? ' searchmoves ' + only.join(' ') : ''),
        );
      });
    this.queue = this.queue.then(run);
    return Promise.race([this.queue, this.failed]);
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

/** Stockfish, with nothing left to do of what it was asked before. */
function readyStockfish(): Stockfish {
  if (stockfish) stockfish.stop();
  else {
    const started = new Stockfish(() => {
      if (stockfish === started) stockfish = undefined;
    });
    stockfish = started;
  }
  return stockfish;
}

function readyMaia(): Promise<Maia> {
  if (!maia) {
    maia = Maia.load();
    maia.catch(() => (maia = undefined));
  }
  return maia;
}

/** A position as Stockfish is asked about it. */
class Asked {
  readonly white: boolean;
  /** How many moves it has. */
  readonly legal: number;
  private readonly moves: ReturnType<typeof legalMoves>;

  constructor(readonly fen: string) {
    this.white = fen.split(' ')[1] === 'w';
    this.moves = legalMoves(fen);
    this.legal = this.moves.length;
  }

  /** Stockfish writes castling as e1g1, the card as e1h1. */
  asCard(lines: Line[]): Line[] {
    const written = new Map(this.moves.map(m => [m.standard, m.uci]));
    return lines.map(l => ({ ...l, uci: written.get(l.uci) || l.uci }));
  }

  /** `ucis`, as the card writes them, for Stockfish. */
  standard(ucis: Set<string>): string[] {
    return this.moves.filter(m => ucis.has(m.uci)).map(m => m.standard);
  }
}

const reason = (e: unknown): string => (e instanceof Error ? e.message : String(e));

/** One analysis, until the next one or `stop`. */
class Look {
  private readonly mine = ++generation;
  private readonly at: Asked;
  private readonly sf: Stockfish;
  private policy: Policy = [];
  private wdl: number | null = null;

  constructor(
    private readonly p: Position,
    private readonly to: Listener,
  ) {
    this.sf = readyStockfish();
    this.at = new Asked(p.fens[p.fens.length - 1]);
  }

  private get current(): boolean {
    return this.mine === generation;
  }

  private noMaia(e: unknown): void {
    if (this.current) this.to.noMaia(reason(e));
  }

  async run(): Promise<void> {
    if (!this.at.legal) return this.to.status('');
    try {
      if (!maia) this.to.status('Loading Maia-3…');
      ({ policy: this.policy, wdl: this.wdl } = await (await readyMaia()).ask(this.p));
    } catch (e) {
      this.noMaia(e);
    }
    if (!this.current) return;
    this.to.status('Loading Stockfish…');
    try {
      if (this.policy.length) await this.replies();
      if (this.current && this.p.threats) await this.threats();
      if (this.current) await this.live();
    } catch (e) {
      if (this.current) this.to.status('Stockfish stopped: ' + reason(e));
    }
  }

  /** The best `lines` of a short search. */
  private async quick(at: Asked, lines: number, only?: string[], ms = 0): Promise<Line[]> {
    let found: Line[] = [];
    const onDepth = (_depth: number, l: Line[]) => {
      found = l;
      return this.current;
    };
    await this.sf.search(at.fen, lines, REPLY_DEPTH, onDepth, only, ms);
    return found;
  }

  /** The moves Maia-3 expects, judged. */
  private async replies(): Promise<void> {
    const { at, policy } = this;
    const shown = new Set(likely(policy));
    let only: string[] | undefined;
    if (!this.p.theirs) {
      // On the player's turn just these moves and the best two (a move is marked against another one), so that the
      // analysis starts soon.
      const best = await this.quick(at, Math.min(2, at.legal));
      if (!this.current) return;
      only = [...new Set([...at.standard(shown), ...best.map(l => l.uci)])];
    }
    const all = at.asCard(await this.quick(at, only ? only.length : at.legal, only));
    if (!this.current) return;
    const judged = judge(all, at.legal, at.white, policy).filter(m => shown.has(m.uci));
    if (only) for (const m of judged) delete m.info.sf; // its rank among a few moves only
    this.to.replies(judged);
  }

  /** What the side that is not to move would win by a move now. */
  private async threats(): Promise<void> {
    const fen = passed(this.at.fen);
    if (!fen) return;
    const other = new Asked(fen);
    const [now] = await this.quick(this.at, 1, undefined, THREAT_MS);
    if (!this.current) return;
    const first = await this.quick(other, Math.min(THREAT_LINES, other.legal), undefined, THREAT_MS);
    if (!this.current) return;
    let policy: Policy = [];
    try {
      if (maia) ({ policy } = await (await maia).ask({ fens: [fen], ratings: this.p.ratings, theirs: !this.p.theirs }));
    } catch (e) {
      this.noMaia(e); // Stockfish's threats and the analysis go on without it
    }
    const missing = other.standard(new Set(likely(policy))).filter(uci => !first.some(l => l.uci === uci));
    const rest = missing.length && this.current ? await this.quick(other, missing.length, missing, THREAT_MS) : [];
    if (!this.current || !now) return;
    this.to.threats(threats(now, first, other.asCard([...first, ...rest]), other.legal, other.white, policy));
  }

  /** The best moves, deeper and deeper, with another line for as long as the last one is close to the best. */
  private async live(): Promise<void> {
    const { at, policy } = this;
    let lines = Math.min(2, at.legal);
    let reported = 0;
    for (;;) {
      let wider = false;
      await this.sf.search(at.fen, lines, MAX_DEPTH, (depth, raw) => {
        if (!this.current) return false;
        const found = at.asCard(raw);
        if (depth >= SETTLE && lines < at.legal && needsMore(found, at.white)) {
          wider = true;
          return false;
        }
        if (depth >= reported) {
          reported = depth;
          this.to.live(depth, judge(found, at.legal, at.white, policy), this.wdl);
        }
        return true;
      });
      if (!wider || !this.current) return;
      lines++;
    }
  }
}

/** Analyse `p`, telling `to` what is found, until the next `look` or `stop`. */
export const look = (p: Position, to: Listener): Promise<void> => new Look(p, to).run();

/** Every move of a position, judged, and what Maia-3 would play there: what a game being played needs. */
export async function assess(fens: string[], ratings: Position['ratings']): Promise<Assessment> {
  const mine = ++generation;
  const sf = readyStockfish();
  const { policy, wdl } = await (await readyMaia()).ask({ fens, ratings, theirs: false });
  const at = new Asked(fens[fens.length - 1]);
  let lines: Line[] = [];
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    sf.search(at.fen, at.legal, PLAY_DEPTH, (_d, found) => {
      lines = found;
      return mine === generation;
    }),
    new Promise<never>((_, fail) => {
      timer = setTimeout(() => fail(new Error('Stockfish did not answer')), 60000);
    }),
  ]).finally(() => clearTimeout(timer));
  if (mine !== generation) throw new Error('stopped');
  if (!lines.length) throw new Error('Stockfish found no move');
  return { moves: judge(at.asCard(lines), at.legal, at.white, policy), policy, wdl };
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

// In the worker this file only starts Stockfish. It searches in promises that nobody waits for: what fails in them is
// thrown again, or the page would not hear of it.
declare function importScripts(url: string): void;
if (typeof document === 'undefined' && typeof importScripts === 'function') {
  self.addEventListener('unhandledrejection', e => {
    throw e.reason;
  });
  importScripts(FILES.stockfish);
}
