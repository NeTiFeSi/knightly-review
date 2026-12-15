# Third-party notices

Knightly Review is licensed under the GNU Affero General Public License v3 or later (see `LICENSE`). It includes,
bundles or downloads the following.

## Code ported into this repository

### lichess-puzzler tagger (AGPL-3.0-or-later)

`core/knightly/cook.py` and `core/knightly/cookutil.py` are ported from
[lichess-puzzler](https://github.com/ornicar/lichess-puzzler) `tagger/cook.py` and `tagger/util.py`
(Copyright (C) the lichess-puzzler authors, AGPL-3.0-or-later). They tag a puzzle with Lichess's puzzle themes.

They are not a verbatim copy. The changes from upstream are:

- Imports, a local `Puzzle` class and no logging setup (the original port).
- Formatted with `ruff format` at 120 columns, so line breaks and parentheses differ from upstream.
- Style fixes required by ruff, with no change to what the code does:
  - imports sorted and merged, and `List[...]`/`Optional[...]` written as `list[...]`/`X | None` (Python 3.11+);
  - nested `if` statements merged into one condition (`SIM102`);
  - `True if x else False` and `if c: return True; return False` returned directly (`SIM210`, `SIM103`);
  - `not a in b` written `a not in b`, and a list comprehension inside `all()` made a generator (`C419`).

If a diff against upstream looks large, that is the formatting. When porting upstream changes, run
`ruff format` on the result and compare behaviour with `core/tests/test_motifs.py`.

### Maia-3 input encoding (AGPL-3.0)

The board encoding and move list in `core/knightly/engine/maia.py` (`encode`, `MOVES`, `move_index`) follow
[maia3](https://github.com/CSSLab/maia3) `maia3/dataset.py` and `maia3/utils.py` (Copyright (C) the Maia-3 authors,
AGPL-3.0), rewritten with numpy; their output matches the original exactly on real games.
`core/knightly/engine/maia_helper.py` calls the maia3 package itself, from a Python where the user installed it.

Maia-3 is described in: Daniel Monroe, George Eilender, Philip Chalmers, Zhenwei Tang and Ashton Anderson,
"Chessformer: A Unified Architecture for Chess Modeling", ICLR 2026.

## Libraries bundled into the add-on

| Component | Licence | Where |
| --- | --- | --- |
| [python-chess](https://github.com/niklasf/python-chess) 1.11.2 | GPL-3.0-or-later | vendored into the `.ankiaddon` by `addon/build.py` |
| [chessground](https://github.com/lichess-org/chessground) 9.x | GPL-3.0-or-later | bundled into `_knightly.js` |
| [chessops](https://github.com/niklasf/chessops) 0.15.x | GPL-3.0-or-later | bundled into `_knightly.js` |

`requests` (Apache-2.0) is not bundled: Anki ships it.

## Data and artwork

- **Openings table** (`core/knightly/data/openings.tsv`): Lichess
  [chess-openings](https://github.com/lichess-org/chess-openings), CC0 1.0 (public domain).
- **Piece set**: "cburnett" by Colin M. L. Burnett, as shipped in chessground
  (`chessground.cburnett.css`), GPL-2.0-or-later. It is embedded in `_knightly.js`.

## Play-out engines, shipped with the add-on and put in the collection media when the play-out is on

| Component | Licence | Media file |
| --- | --- | --- |
| [Stockfish](https://github.com/official-stockfish/Stockfish) 19 lite, single-threaded WebAssembly build of [stockfish.js](https://github.com/nmrugg/stockfish.js) 19.0.1 | GPL-3.0 | `_kr_sf_lite.js`, `_kr_sf_lite.wasm` |
| [maia3-js](https://www.npmjs.com/package/maia3-js) 0.2.0 (Cem Unuvar) | MIT | bundled into `_kr_playout.js` |
| [ONNX Runtime Web](https://github.com/microsoft/onnxruntime) 1.31.1 | MIT | bundled into `_kr_playout.js`; `_kr_ort.wasm` |
| Maia-3 5M model by CSSLab (University of Toronto), in the ONNX export bundled with maia3-js | see below | `_kr_maia3_5m.onnx` |

The Maia-3 weights are published by CSSLab alongside the [maia3](https://github.com/CSSLab/maia3) code
(AGPL-3.0) without a licence statement of their own; we ship them on the understanding that redistribution is
allowed. As the authors ask, please cite: Daniel Monroe, George Eilender, Philip Chalmers, Zhenwei Tang and
Ashton Anderson, "Chessformer: A Unified Architecture for Chess Modeling", ICLR 2026.

## Downloaded or installed by the user, not distributed here

- [Stockfish](https://stockfishchess.org/) (GPL-3.0). The add-on can download the official build from the Stockfish
  GitHub releases into its own folder, or use one you installed. Source: <https://github.com/official-stockfish/Stockfish>.
- Maia-3 (optional; Engine page of the settings), downloaded into the add-on's folder:
  - the [Maia3-5M](https://huggingface.co/UofTCSSLab/Maia3-5M) model by CSSLab (University of Toronto), in the ONNX
    export of [maia3-js](https://huggingface.co/cemoss17/maia3-onnx) (MIT), pinned to one version and checked by its
    SHA-256. The model card states no licence; the maia3 code is AGPL-3.0;
  - [ONNX Runtime](https://github.com/microsoft/onnxruntime) (MIT) and [NumPy](https://numpy.org/) (BSD-3-Clause), the
    official wheels from PyPI for the Python Anki runs, checked by their SHA-256.

## Used to make the documentation videos, not distributed in the add-on

- [Piper](https://github.com/OHF-Voice/piper1-gpl) (GPL-3.0) speaks the narration, with the `en_GB-alba-medium` voice,
  trained on a Scottish English speech dataset from the Centre for Speech Technology Research, University of
  Edinburgh ([CC BY 4.0](https://datashare.ed.ac.uk/handle/10283/3270)). Both are downloaded by
  `card/e2e/video.mjs setup` into a cache folder, not stored in the repository. The videos in `docs/video/` carry the
  synthetic voice.
- The background music is "Chess Tactician" by advikgam, from [Pixabay](https://pixabay.com/music/rock-chess-tactician-307666/),
  under the [Pixabay Content License](https://pixabay.com/service/license-summary/): free to use in a video, without
  attribution, but not to redistribute as a file of its own. Only the finished videos in `docs/video/` are in the
  repository, with the music mixed in; the track itself is not. A CC0 recording of Bach's *Well-Tempered Clavier*,
  Prelude and Fugue No. 1 (Musopen, on
  [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:JS_Bach_-_Well_Tempered_Clavier_-_Prelude_in_Fugue_No.1_in_C_major.ogg))
  is the free alternative `video.mjs setup` downloads.
