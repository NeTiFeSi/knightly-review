# Spike for #87 (play-out cards)

Throwaway measurements, not product code.

- `spike.js` (built by `build_spike.mjs` into `media/`): loads Stockfish 19 lite (single-threaded WASM) and
  maia3-js 5M (onnxruntime-web, wasm only) from the collection media, inside the card's page, and times them.
  `drive.mjs desktop|android <device>` puts the media in the e2e test profile / test app and runs it over DevTools.
  `persist.mjs`: does the page survive a card change (AnkiDroid's new study screen)?
- `maia_values.mjs`: Maia-3's value head on every fixture position of #91 (`analysis/q2.py` compares it with
  Stockfish's win% as a predictor of the result).
- `analysis/q1*.py`: lite with node / depth / time limits, and one long traced search, against full Stockfish at depth 20.
- `analysis/perm*.py`: does the same position reached by different move orders get the same evaluation?
