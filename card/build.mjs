// Bundles the card into one Anki media file, dist/_knightly_game.js (the leading underscore keeps Anki's "Check
// Media" from deleting it), with the note type's templates next to it.
import * as esbuild from 'esbuild';
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';

const watch = process.argv.includes('--watch');
const options = {
  entryPoints: ['src/main.ts'],
  bundle: true,
  format: 'iife',
  globalName: 'KnightlyGame',
  target: ['es2018'],
  loader: { '.css': 'text' },
  minify: !watch,
  sourcemap: watch ? 'inline' : false,
  legalComments: 'eof',
  outfile: 'dist/_knightly_game.js',
  logLevel: 'info',
};

mkdirSync('dist', { recursive: true });
copyFileSync('templates/style.css', 'dist/style.css');
const card = readFileSync('templates/card.html', 'utf8');
for (const side of ['front', 'back']) writeFileSync(`dist/${side}.html`, card.replace('SIDE', side));
// Stockfish and Maia-3 for clients without the add-on, loaded only when the player asks for them.
const mobile = {
  ...options,
  entryPoints: ['src/mobile/engine.ts'],
  globalName: 'KnightlyMobile',
  target: ['es2020'],
  outfile: 'dist/_kr_mobile.js',
};
for (const o of [options, mobile]) {
  if (watch) await (await esbuild.context(o)).watch();
  else await esbuild.build(o);
}
