// The play-out engines (#87), a media file of their own (_kr_playout.js), loaded by the card only when a play-out
// starts: Stockfish 19 lite (single-threaded WASM) as the judge, Maia-3 5M (maia3-js on onnxruntime-web) as the
// opponent. Everything is fetched by the page from the collection media: on Anki desktop a Web Worker can't
// fetch from the media server, so the worker gets the bytes from the page.
import * as ort from 'onnxruntime-web';
import { Maia3 } from 'maia3-js/web';

const FILES = {
  sf: '_kr_sf_lite.js',
  sfWasm: '_kr_sf_lite.wasm',
  model: '_kr_maia3_5m.onnx',
  ortWasm: '_kr_ort.wasm',
};
/** Nodes per lite search (spike of #87: the agreement with full Stockfish stops growing about here). */
const NODES = 30000;
/** Longest wait for a search with its own node count (the second look, 300k nodes): a hang past it. */
const LONG_SEARCH_TIMEOUT = 120000;
/** Longest wait for a usual search (30k nodes). */
const SEARCH_TIMEOUT = 60000;
/** Longest wait for one Maia-3 move: the 5M model answers in well under a second, so this is a hang. */
const MAIA_TIMEOUT = 30000;

/** `p`, or a rejection after `ms`: a hang must not leave the card waiting for ever. */
function within<T>(p: Promise<T>, ms: number, what: string): Promise<T> {
  return new Promise((ok, bad) => {
    const t = setTimeout(() => bad(new Error(what + ' did not answer')), ms);
    p.then(
      v => (clearTimeout(t), ok(v)),
      e => (clearTimeout(t), bad(e)),
    );
  });
}

async function get(name: string): Promise<Response> {
  const r = await fetch(name);
  if (!r.ok) throw new Error(name + ': HTTP ' + r.status);
  return r;
}

async function bytes(name: string): Promise<ArrayBuffer> {
  return (await get(name)).arrayBuffer();
}

class Lite {
  private queue: Promise<unknown> = Promise.resolve();
  private listeners: ((line: string) => void)[] = [];
  /** Set when a search timed out: the worker was stopped, and every later judgement fails. */
  private dead?: Error;

  private constructor(private readonly w: Worker) {
    w.onmessage = e => this.listeners.slice().forEach(f => f(String(e.data)));
  }

  static async start(): Promise<Lite> {
    const [js, wasm] = await Promise.all([get(FILES.sf).then(r => r.text()), bytes(FILES.sfWasm)]);
    const src =
      "let __b;self.fetch=()=>Promise.resolve(new Response(__b,{headers:{'content-type':'application/wasm'}}));" +
      'self.__sf=' + JSON.stringify(js) + ';' +
      'self.onmessage=(e)=>{__b=e.data;self.onmessage=null;(0,eval)(self.__sf);};';
    const w = new Worker(URL.createObjectURL(new Blob([src], { type: 'text/javascript' })) + '#lite.wasm');
    w.postMessage(wasm, [wasm]);
    const lite = new Lite(w);
    await lite.until(() => w.postMessage('uci'), /^uciok/, 20000);
    w.postMessage('setoption name UCI_ShowWDL value true');
    await lite.until(() => w.postMessage('isready'), /^readyok/, 10000);
    return lite;
  }

  private until(send: () => void, re: RegExp, timeout: number, lines?: string[]): Promise<string> {
    return new Promise((ok, bad) => {
      const drop = () => {
        const i = this.listeners.indexOf(f);
        if (i >= 0) this.listeners.splice(i, 1);
      };
      const t = setTimeout(() => {
        // The worker may still be searching: its late answer must not reach a later search, so it goes.
        drop();
        this.w.terminate();
        this.dead = new Error('Stockfish lite did not answer');
        bad(this.dead);
      }, timeout);
      const f = (l: string) => {
        if (lines) lines.push(l);
        if (!re.test(l)) return;
        clearTimeout(t);
        drop();
        ok(l);
      };
      this.listeners.push(f);
      send();
    });
  }

  /**
   * The side to move's expected score at `fen` (lite's WDL, win + draw / 2), and its best move. One search at a time.
   * A search with its own `nodes` starts from an empty hash, so the shallower searches before it don't steer it.
   */
  judge(fen: string, nodes?: number): Promise<{ score: number; best?: string }> {
    const run = async () => {
      if (this.dead) throw this.dead;
      const lines: string[] = [];
      if (nodes) {
        await this.until(
          () => {
            this.w.postMessage('ucinewgame');
            this.w.postMessage('isready');
          },
          /^readyok/,
          10000,
        );
      }
      await this.until(() => {
        this.w.postMessage('position fen ' + fen);
        this.w.postMessage('go nodes ' + (nodes || NODES));
      }, /^bestmove/, nodes ? LONG_SEARCH_TIMEOUT : SEARCH_TIMEOUT, lines);
      const bm = /^bestmove (\S+)/.exec(lines[lines.length - 1] || '');
      const best = bm && bm[1] !== '(none)' ? bm[1] : undefined;
      for (let i = lines.length - 1; i >= 0; i--) {
        const m = / wdl (\d+) (\d+) (\d+)/.exec(lines[i]);
        if (m && !/ (lower|upper)bound/.test(lines[i])) return { score: (+m[1] + +m[2] / 2) / 1000, best };
      }
      throw new Error('Stockfish lite gave no WDL');
    };
    const next = this.queue.then(run, run);
    this.queue = next.catch(() => undefined);
    return next;
  }

  /** Whether a search timed out or close() ran: then every judgement fails. */
  get isDead(): boolean {
    return !!this.dead;
  }

  /** Stop the worker: every later judgement fails. */
  close(): void {
    this.w.terminate();
    this.dead = this.dead || new Error('Stockfish lite was stopped');
  }
}

export interface PlayoutEngines {
  judge(fen: string, nodes?: number): Promise<number>;
  judgeBest(fen: string, nodes?: number): Promise<{ score: number; best?: string }>;
  maia(fen: string, prior: string[], selfElo: number, oppoElo: number): Promise<{ uci: string; win: number }>;
  /** Free the engines (lite's worker, Maia-3's session): the card drops engines that failed and loads new ones. */
  close(): void;
  /** False once lite's worker was stopped or a Maia-3 move hung: no card can use them any more. */
  alive(): boolean;
}

async function create(): Promise<PlayoutEngines> {
  const starting = Lite.start();
  starting.catch(() => undefined); // handled below; while Maia-3 loads, a failed start is not an unhandled rejection
  let maia: Maia3 | undefined;
  try {
    const [model, ortWasm] = await Promise.all([bytes(FILES.model), bytes(FILES.ortWasm)]);
    ort.env.wasm.wasmBinary = ortWasm;
    ort.env.wasm.numThreads = 1;
    maia = new Maia3({ variant: '5m', modelBytes: model, numThreads: 1, proxy: false });
    await maia.load();
  } catch (e) {
    // lite may have started: its worker must not outlive the failed load
    starting.then(l => l.close(), () => undefined);
    if (maia) void maia.close().catch(() => undefined);
    throw e;
  }
  const m = maia;
  let hung = false;
  let lite: Lite;
  try {
    lite = await starting;
  } catch (e) {
    void m.close().catch(() => undefined);
    throw e;
  }
  return {
    // a number, as cards from before the hints read it; `judgeBest` adds lite's best move
    judge: (fen, nodes) => lite.judge(fen, nodes).then(j => j.score),
    judgeBest: (fen, nodes) => lite.judge(fen, nodes),
    async maia(fen, prior, selfElo, oppoElo) {
      // temperature 1: the move is drawn from the policy, the way humans of this rating choose
      const r = await within(
        m.predict({ fen, priorFens: prior.slice(-7), selfElo, oppoElo, temperature: 1, topK: 0 }),
        MAIA_TIMEOUT,
        'Maia-3',
      ).catch(e => {
        if (/did not answer/.test(String(e && e.message))) hung = true;
        throw e;
      });
      return { uci: r.bestMove, win: r.winProbability };
    },
    alive: () => !lite.isDead && !hung,
    close() {
      lite.close();
      void m.close().catch(() => undefined);
    },
  };
}

// The card's src/engines.ts declares window.KRPlayout and reads it; this bundle only sets it.
(window as unknown as { KRPlayout: { create: () => Promise<PlayoutEngines> } }).KRPlayout = { create };
