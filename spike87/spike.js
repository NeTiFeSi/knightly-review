// #87 spike: in the card's own page, load Stockfish lite and Maia-3 5M from the collection media, and time them.
// Results go to window.__kr87 (read over DevTools) and on screen.
import { Maia3 } from "maia3-js/web";
import * as ort from "onnxruntime-web";
const R = (window.__kr87 = { done: false, steps: [] });
const t0 = performance.now();
const log = (k, v) => { R.steps.push([k, v]); R[k] = v; show(); };
const ms = (t) => Math.round(performance.now() - t);
function show() {
  let el = document.getElementById("kr87");
  if (!el) { el = document.createElement("pre"); el.id = "kr87"; el.style.cssText = "position:fixed;z-index:99999;left:0;top:0;background:#fffe;color:#000;font:12px monospace;padding:6px;max-width:100vw;white-space:pre-wrap"; document.body.appendChild(el); }
  el.textContent = "#87 spike\n" + R.steps.map(([k, v]) => k + ": " + (typeof v === "object" ? JSON.stringify(v) : v)).join("\n");
}
const mem = () => (performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576) + " MB JS heap" : "n/a");
const FENS = [
  "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5Q2/PPPP1PPP/RNB1K1NR b KQkq - 3 3",
  "r2q1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP3PPP/R2QKB1R w KQ - 0 10",
  "8/5pk1/6p1/3P4/2r5/6P1/5PK1/3R4 w - - 0 40",
  "r4rk1/1pp1qppp/p1np1n2/2b1p3/2B1P1b1/P1NP1N2/1PP1QPPP/R1B2RK1 w - - 4 10",
];
async function sfWorker() {
  // Anki desktop: a worker can't fetch from the media server, so the page fetches both files and the worker's
  // fetch answers with the wasm it was given.
  const [js, wasm] = await Promise.all([fetch("_kr87_sf.js").then((r) => r.text()), fetch("_kr87_sf.wasm").then((r) => r.arrayBuffer())]);
  const pre = "let __b;self.fetch=()=>Promise.resolve(new Response(__b,{headers:{'content-type':'application/wasm'}}));";
  const boot = "self.onmessage=(e)=>{__b=e.data;self.onmessage=null;" + "importScripts(URL_SF)" + "};";
  const blob = new Blob([pre, "self.__sf=" + JSON.stringify(js) + ";", "self.onmessage=(e)=>{__b=e.data;self.onmessage=null;(0,eval)(self.__sf);};"], { type: "text/javascript" });
  const w = new Worker(URL.createObjectURL(blob) + "#sf.wasm");
  w.postMessage(wasm, [wasm]);
  return w;
}
function sf() {
  return new Promise(async (ok, bad) => {
    const t = performance.now();
    let w;
    try { w = await sfWorker(); } catch (e) { return bad(e); }
    const waiters = [];
    w.onmessage = (e) => { const l = String(e.data); for (const x of [...waiters]) if (x.re.test(l)) { waiters.splice(waiters.indexOf(x), 1); x.res(l); } else x.lines?.push(l); };
    w.onerror = (e) => bad(new Error("worker: " + (e.message || e.filename || "error")));
    const until = (re, lines) => new Promise((res) => waiters.push({ re, res, lines }));
    const cmd = (c) => w.postMessage(c);
    cmd("uci");
    until(/^uciok/).then(async () => {
      cmd("setoption name UCI_ShowWDL value true"); cmd("isready"); await until(/^readyok/);
      log("sf_load_ms", ms(t));
      const out = {};
      for (const [name, go] of [["nodes 30k", "go nodes 30000"], ["nodes 100k", "go nodes 100000"], ["depth 10", "go depth 10"], ["depth 12", "go depth 12"], ["time 200ms", "go movetime 200"]]) {
        let total = 0, nodes = 0;
        for (const f of FENS) {
          cmd("ucinewgame"); cmd("position fen " + f); const lines = []; const s = performance.now();
          cmd(go); await until(/^bestmove/, lines); total += performance.now() - s;
          const last = lines.filter((l) => / nodes /.test(l)).pop() || ""; nodes += +(last.match(/ nodes (\d+)/) || [0, 0])[1];
        }
        out[name] = { ms_per_search: Math.round(total / FENS.length), knps: Math.round(nodes / total) };
        log("sf " + name, out[name]);
      }
      w.terminate(); ok(out);
    });
    setTimeout(() => bad(new Error("stockfish: no uciok in 20 s")), 20000);
  });
}
async function maia() {
  let t = performance.now();
  const buf = await (await fetch("_kr87_maia5m.onnx")).arrayBuffer();
  log("maia_fetch_ms", ms(t) + " (" + Math.round(buf.byteLength / 1048576) + " MB)");
  t = performance.now();
  ort.env.wasm.wasmBinary = await (await fetch("_kr87_ort.wasm")).arrayBuffer();
  log("ort_wasm_fetch_ms", ms(t));
  const m = new Maia3({ variant: "5m", modelBytes: buf, numThreads: 1, proxy: false });
  await m.load();
  log("maia_session_ms", ms(t));
  log("memory_after_maia", mem());
  for (const k of [0, 5]) {
    const s = performance.now(); let n = 0;
    for (const f of FENS) { await m.predict({ fen: f, selfElo: 1500, oppoElo: 1500, topK: k }); n++; }
    log(`maia_predict_ms (topK ${k})`, Math.round((performance.now() - s) / n));
  }
  const r = await m.predict({ fen: FENS[1], selfElo: 1500, oppoElo: 1500 });
  log("maia_sample", { best: r.bestMove, win: +r.winProbability.toFixed(3) });
}
(async () => {
  log("ua", navigator.userAgent); log("origin", location.origin); log("isolated", String(self.crossOriginIsolated)); log("memory_start", mem());
  try { await sf(); } catch (e) { log("sf_error", String(e && e.message || e)); }
  try { await maia(); } catch (e) { log("maia_error", String(e && e.stack || e).slice(0, 600)); }
  log("total_ms", ms(t0)); R.done = true;
})();
