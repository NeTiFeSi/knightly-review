import { build } from "esbuild";
import { copyFileSync, mkdirSync } from "node:fs";
mkdirSync("media", { recursive: true });
await build({ entryPoints: ["spike.js"], bundle: true, format: "iife", outfile: "media/_kr87_spike.js", minify: true,
  alias: { "onnxruntime-web": "./node_modules/onnxruntime-web/dist/ort.wasm.bundle.min.mjs" }, logLevel: "warning", target: "es2020" });
copyFileSync("node_modules/onnxruntime-web/dist/ort-wasm-simd-threaded.wasm", "media/_kr87_ort.wasm");
copyFileSync("node_modules/stockfish/bin/stockfish-19-lite-single.js", "media/_kr87_sf.js");
copyFileSync("node_modules/stockfish/bin/stockfish-19-lite-single.wasm", "media/_kr87_sf.wasm");
copyFileSync("node_modules/maia3-js/models/maia3_5m.onnx", "media/_kr87_maia5m.onnx");
