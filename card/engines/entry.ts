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

  /** The side to move's expected score at `fen` (lite's WDL, win + draw / 2). One search at a time. */
  judge(fen: string): Promise<number> {
    const run = async () => {
      if (this.dead) throw this.dead;
      const lines: string[] = [];
      await this.until(() => {
        this.w.postMessage('position fen ' + fen);
        this.w.postMessage('go nodes ' + NODES);
      }, /^bestmove/, 60000, lines);
      for (let i = lines.length - 1; i >= 0; i--) {
        const m = / wdl (\d+) (\d+) (\d+)/.exec(lines[i]);
        if (m && !/ (lower|upper)bound/.test(lines[i])) return (+m[1] + +m[2] / 2) / 1000;
      }
      throw new Error('Stockfish lite gave no WDL');
    };
    const next = this.queue.then(run, run);
    this.queue = next.catch(() => undefined);
    return next;
  }
}

export interface PlayoutEngines {
  judge(fen: string): Promise<number>;
  maia(fen: string, prior: string[], selfElo: number, oppoElo: number): Promise<{ uci: string; win: number }>;
}

async function create(): Promise<PlayoutEngines> {
  const [lite, model, ortWasm] = await Promise.all([Lite.start(), bytes(FILES.model), bytes(FILES.ortWasm)]);
  ort.env.wasm.wasmBinary = ortWasm;
  ort.env.wasm.numThreads = 1;
  const maia = new Maia3({ variant: '5m', modelBytes: model, numThreads: 1, proxy: false });
  await maia.load();
  return {
    judge: fen => lite.judge(fen),
    async maia(fen, prior, selfElo, oppoElo) {
      // temperature 1: the move is drawn from the policy, the way humans of this rating choose
      const r = await maia.predict({ fen, priorFens: prior.slice(-7), selfElo, oppoElo, temperature: 1, topK: 0 });
      return { uci: r.bestMove, win: r.winProbability };
    },
  };
}

declare global {
  interface Window {
    KRPlayout?: { create: () => Promise<PlayoutEngines> };
  }
}
window.KRPlayout = { create };
