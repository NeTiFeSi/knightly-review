# Third-party notices

Knightly Review is licensed under the GNU Affero General Public License v3 or later (see `LICENSE`).

## Ported into this repository

The board encoding and move list in `core/knightly/engine/maia.py` follow [maia3](https://github.com/CSSLab/maia3) `maia3/dataset.py` and `maia3/utils.py` (Copyright (C) the Maia-3 authors, AGPL-3.0), rewritten with numpy.

The table of Lichess and Chess.com ratings in `core/knightly/ratings.json` has the values of ChessGoals' [Rating Comparisons](https://chessgoals.com/rating-comparison) (July 2026).

Maia-3 is described in: Daniel Monroe, George Eilender, Philip Chalmers, Zhenwei Tang and Ashton Anderson, "Chessformer: A Unified Architecture for Chess Modeling", ICLR 2026.

## Bundled into the add-on

| Component | Licence | Where |
| --- | --- | --- |
| [python-chess](https://github.com/niklasf/python-chess) 1.11.2 | GPL-3.0-or-later | vendored by `addon/build.py` |
| [chessground](https://github.com/lichess-org/chessground) 9.x | GPL-3.0-or-later | `_knightly_game.js` |
| [chessops](https://github.com/niklasf/chessops) 0.15.x | GPL-3.0-or-later | `_knightly_game.js` |
| "cburnett" pieces by Colin M. L. Burnett, as shipped in chessground | GPL-2.0-or-later | `_knightly_game.js` |
| [chess-openings](https://github.com/lichess-org/chess-openings) by Lichess | CC0-1.0 | `core/knightly/openings.tsv` |

`requests` (Apache-2.0) is not bundled: Anki ships it.

## Downloaded by the user, not distributed here

- [Stockfish](https://stockfishchess.org/) (GPL-3.0).
- The [Maia3-5M](https://huggingface.co/UofTCSSLab/Maia3-5M) model by CSSLab, in the ONNX export of [maia3-js](https://huggingface.co/cemoss17/maia3-onnx) (MIT), pinned and checked by its SHA-256. The model card states no licence; the maia3 code is AGPL-3.0.
- For analysis on phones: [Stockfish.js](https://github.com/nmrugg/stockfish.js) 19.0.2 (GPL-3.0) and [ONNX Runtime Web](https://github.com/microsoft/onnxruntime) 1.31.1 (MIT), from their GitHub release and npm (by way of jsDelivr), checked by their SHA-256.
- [ONNX Runtime](https://github.com/microsoft/onnxruntime) (MIT) and [NumPy](https://numpy.org/) (BSD-3-Clause), the official wheels from PyPI, checked by their SHA-256.
