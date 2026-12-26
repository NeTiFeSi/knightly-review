// Stockfish and Maia-3 in the card itself: the analysis on Anki clients that have no add-on (AnkiDroid), and "play from
// here" on all of them. Both run from files in the collection's media. Nothing here can change the note.
import type { Ratings } from '../ratings';
import { Chess } from 'chessops/chess';
import { parseFen } from 'chessops/fen';
import type { LiveMove, Threat } from '../arrows';
import { judge, likely, Line, Policy, THREAT_LINES, threats } from './judge';
import { encode, legalMoves, outcomeOf, passed, policyOf } from './maia';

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
const THREAT_MS = 2000; // for each search for threats, which can take long in a decided position
const PLAY_DEPTH = 11; // of the search of every move that marks the moves of a game being played

export interface Listener {
  live(depth: number, moves: LiveMove[], wdl: number | null): void;
  replies(moves: LiveMove[]): void;
  threats(moves: Threat[]): void;
  status(text: string): void;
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
   * returns false to end the search. `only`: the moves to search, all without it. `ms`: the most
   * it may take. */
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
        this.worker.postMessage('go depth ' + depth + (ms ? ' movetime ' + ms : '') + (only.length ? ' searchmoves ' + only.join(' ') : ''));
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
    const quick = async (lines: number, only?: string[], at = fen, ms = 0) => {
      let found: Line[] = [];
      await sf.search(
        at,
        lines,
        REPLY_DEPTH,
        (_d, l) => {
          found = l;
          return current();
        },
        only,
        ms,
      );
      return found;
    };
    if (policy.length) {
      const shown = new Set(likely(policy));
      let only: string[] | undefined;
      if (!p.theirs) {
        // On the player's turn just these moves and the best two (a move is marked against another one), so that the
        // analysis starts soon.
        const best = await quick(Math.min(2, legal));
        if (!current()) return;
        const standard = legalMoves(fen).filter(m => shown.has(m.uci)).map(m => m.standard);
        only = [...new Set([...standard, ...best.map(l => l.uci)])];
      }
      const all = asCard(await quick(only ? only.length : legal, only));
      if (!current()) return;
      const judged = judge(all, legal, white, policy).filter(m => shown.has(m.uci));
      if (only) for (const m of judged) delete m.info.sf; // its rank among a few moves only
      to.replies(judged);
    }
    const other = p.threats ? passed(fen) : undefined;
    if (other) {
      const [now] = await quick(1, undefined, fen, THREAT_MS);
      if (!current()) return;
      const moves = legalMoves(other);
      const found = await quick(Math.min(THREAT_LINES, moves.length), undefined, other, THREAT_MS);
      const first = found.slice();
      if (!current()) return;
      const ask = { fens: [other], ratings: p.ratings, theirs: !p.theirs };
      let theirs: Policy = [];
      try {
        if (maia) theirs = (await (await maia).ask(ask)).policy;
      } catch (e) {
        fail(e); // Stockfish's threats and the analysis go on without it
      }
      const expected = new Set(likely(theirs));
      const missing = moves.filter(m => expected.has(m.uci) && !found.some(l => l.uci === m.standard)).map(m => m.standard);
      if (missing.length && current()) found.push(...(await quick(missing.length, missing, other, THREAT_MS)));
      if (!current()) return;
      const name = new Map(moves.map(m => [m.standard, m.uci]));
      const named = found.map(l => ({ ...l, uci: name.get(l.uci) || l.uci }));
      if (now) to.threats(threats(now, first, named, moves.length, !white, theirs));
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

/** Every move of a position, judged, and what Maia-3 would play there: what a game being played needs. */
export async function assess(fens: string[], ratings: Position['ratings']): Promise<Assessment> {
  const mine = ++generation;
  listener = undefined;
  if (!stockfish)
    stockfish = new Stockfish(() => {
      stockfish?.close();
      stockfish = undefined;
    });
  else stockfish.stop();
  const sf = stockfish;
  if (!maia) {
    maia = Maia.load();
    maia.catch(() => (maia = undefined));
  }
  const fen = fens[fens.length - 1];
  const { policy, wdl } = await (await maia).ask({ fens, ratings, theirs: false });
  const written = new Map(legalMoves(fen).map(m => [m.standard, m.uci]));
  const legal = written.size;
  let lines: Line[] = [];
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    sf.search(fen, legal, PLAY_DEPTH, (_d, found) => {
      lines = found;
      return mine === generation;
    }),
    new Promise<never>((_, fail) => {
      timer = setTimeout(() => fail(new Error('Stockfish did not answer')), 60000);
    }),
  ]).finally(() => clearTimeout(timer));
  if (mine !== generation) throw new Error('stopped');
  if (!lines.length) throw new Error('Stockfish found no move');
  const cards = lines.map(l => ({ ...l, uci: written.get(l.uci) || l.uci }));
  return { moves: judge(cards, legal, fen.split(' ')[1] === 'w', policy), policy, wdl };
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
