// Bundles the card UI into a single Anki media file: dist/_knightly.js
// (the leading underscore keeps Anki's "Check Media" from deleting it).
import * as esbuild from 'esbuild';
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';

const watch = process.argv.includes('--watch');

const options = {
  entryPoints: ['src/main.ts'],
  bundle: true,
  format: 'iife',
  globalName: 'KnightlyReview',
  target: ['es2018'],
  loader: { '.css': 'text' },
  minify: !watch,
  sourcemap: watch ? 'inline' : false,
  legalComments: 'eof',
  outfile: 'dist/_knightly.js',
  logLevel: 'info',
};

/** Inline the shared loader into the card templates → dist/templates/. */
function writeTemplates() {
  mkdirSync('dist/templates', { recursive: true });
  const loader = readFileSync('templates/loader.html', 'utf8').trim();
  for (const name of ['front.html', 'back.html']) {
    const src = readFileSync('templates/' + name, 'utf8').replace('<!--KR_LOADER-->', loader);
    writeFileSync('dist/templates/' + name, src);
  }
  writeFileSync('dist/templates/style.css', readFileSync('templates/style.css', 'utf8'));
}

/**
 * The play-out engines (#87): their own bundle, loaded by the card only when a play-out starts, and the files it
 * fetches from the media (Stockfish lite, the Maia-3 5M model, onnxruntime-web's wasm). All start with "_".
 */
const engineOptions = {
  entryPoints: ['engines/entry.ts'],
  bundle: true,
  format: 'iife',
  target: ['es2020'],
  minify: true,
  legalComments: 'eof',
  outfile: 'dist/_kr_playout.js',
  // the wasm-only build of onnxruntime-web, its glue bundled in, so only the .wasm is fetched
  alias: { 'onnxruntime-web': './node_modules/onnxruntime-web/dist/ort.wasm.bundle.min.mjs' },
  logLevel: 'info',
};
export const ENGINE_MEDIA = {
  '_kr_sf_lite.js': 'node_modules/stockfish/bin/stockfish-19-lite-single.js',
  '_kr_sf_lite.wasm': 'node_modules/stockfish/bin/stockfish-19-lite-single.wasm',
  '_kr_maia3_5m.onnx': 'node_modules/maia3-js/models/maia3_5m.onnx',
  '_kr_ort.wasm': 'node_modules/onnxruntime-web/dist/ort-wasm-simd-threaded.wasm',
};

function copyEngineMedia() {
  mkdirSync('dist', { recursive: true });
  for (const [name, src] of Object.entries(ENGINE_MEDIA)) copyFileSync(src, 'dist/' + name);
}

/** The annotated-game card: its own bundle and templates → dist/game/. */
const gameOptions = { ...options, entryPoints: ['src/game/main.ts'], globalName: 'KnightlyGame', outfile: 'dist/game/_knightly_game.js' };
function writeGameTemplates() {
  mkdirSync('dist/game', { recursive: true });
  for (const name of ['front.html', 'back.html', 'style.css']) copyFileSync('templates/game/' + name, 'dist/game/' + name);
}

writeTemplates();
writeGameTemplates();
copyEngineMedia();
if (watch) {
  const ctx = await esbuild.context(options);
  await ctx.watch();
  await (await esbuild.context(gameOptions)).watch();
  await (await esbuild.context(engineOptions)).watch();
} else {
  await esbuild.build(options);
  await esbuild.build(gameOptions);
  await esbuild.build(engineOptions);
}
