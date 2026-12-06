# knightly (core)

The part that knows chess: fetch games, analyse them, choose mistakes, and write notes in the card's PGN format. It has no Anki imports, so it runs inside the add-on (bundled), from the command line, and later in a helper process or on a server.

Dependencies: `python-chess` (bundled into the add-on) and `requests` (Anki ships it). Python 3.11+.

```sh
uv venv && uv pip install -e .        # or: python -m venv .venv && pip install -e .
python -m unittest discover -s tests  # no network or engine needed
python -m knightly engines            # Stockfish found on this computer
python -m knightly install-options    # how this OS's package manager installs Stockfish
python -m knightly download-stockfish DIR
python -m knightly update --lichess USER --chesscom USER --minutes 5 --max-cards 3 --out notes.json
#   --depth 18 (Stockfish depth), --stockfish PATH
python -m knightly daemon --addon ~/.local/share/Anki2/addons21/<Knightly Review's folder>
python -m knightly stats --addon <the same folder> --out stats.html   # the statistics page
pip install -e '.[mcp]' && python -m knightly mcp --addon <the same folder>   # engine checks over MCP (below)
```

`knightly mcp` is an MCP server over stdio with the project's own definitions (win rate from WDL, the NAG rules of
`select.py`), for checking the engine's verdicts from an MCP client: `analyse` (best lines, by depth or nodes),
`grade` (every legal move's loss and NAG) and `card` (a note's cards, by key or position, and optionally the same
positions graded again at another depth, with the differences). With `--addon` it uses the add-on's settings and
reads its cache, never writing to it (`--write-cache` to share the searches); its own searches go to
`checks.sqlite` next to the CLI's cache. It runs Stockfish on 2 threads (`--threads`), and when the add-on is
searching it waits up to `--wait` seconds (60), then says the engine is busy. To use it from Claude Code:
`claude mcp add knightly -- python -m knightly mcp --addon <folder>`.

`knightly daemon` runs the stages (extract, annotate, select, build) next to Anki, on the add-on's settings,
cache and outbox (see `daemon.py`). Only one of the two runs the stages at a time; the add-on comes first.

| Module | Does |
|---|---|
| `sources/lichess.py`, `sources/chesscom.py` | Download new games into the cache, within each site's limits |
| `sources/lichess_login.py` | "Log in with Lichess" (OAuth PKCE, loopback redirect) |
| `cache.py` | SQLite (WAL) cache: games, evals, HTTP validators, cursors. Safe across threads and processes |
| `engine/discover.py`, `engine/install.py` | Find Stockfish (no other engine is supported); package-manager commands; official Stockfish download |
| `engine/analyse.py` | Stockfish, always with WDL: the annotation's search (MultiPV = 2, streamed until `engine/stopping.py` says the grades settled) and the full search (one line per legal move, MultiPV = every move, fixed depth); both cached per position |
| `engine/stopping.py` | The annotation's stopping rule: stable decision over two depths from depth 6, a mate at once, 4M nodes at most; calibrated against 32M-node searches |
| `thresholds.py`, `spread.py` | How much a move must lose to be a candidate: the median loss of its game phase plus `mad_k` raw MADs, never under the floor (mate positions judged among themselves; no ceiling); the spread is measured on the annotated games of the base (`min_games`, copies counted once) |
| `stats.py`, `similar.py`, `puzzles.py` | How often each move was played at a position and ply; "very similar" positions (same side to move, ≤2 squares differ) and the comments they add; the puzzle records kept in the cache (id = position + ply) |
| `material.py` | Material-only alpha-beta (captures, promotions, check evasions): the material each move keeps, for sacrifices |
| `select.py` | Win-rate loss (engine WDL); whether a position is a puzzle (`build_card`) and its punishment (`build_punish`); good-move and sacrifice tests, NAGs |
| `motifs.py`, `cook.py`, `cookutil.py` | Tactical motifs of a puzzle (Lichess puzzle themes: fork, pin, back rank mate, mate in N, …), tagged with lichess-puzzler's `cook.py` (ported, AGPL) from the best move and the engine's line |
| `phases.py` | Opening, middlegame or endgame: a port of Lichess's game divider (scalachess `Divider`) |
| `openings.py` | Names a game's opening (family), for the notes' tags |
| `notes.py` | PGN with `[%kr N]` tags: cloze 1 the mistake, cloze 2 its punishment; the Notes field; the notes' tags (from the first puzzle) |
| `progress.py` | `Tracker`: what a run is doing (stage with a growing total, per-engine searches with live depth, puzzles found, ply, time left), read from any thread; `describe()` formats it for the add-on window and the CLI (tqdm bars when installed) |
| `supervisor.py`, `stages/` | The stages (extract, annotate, select, build, manage), one thread each, chained through the cache's tables; `Turn`: which process runs them |
| `checks.py`, `mcp_server.py` | Engine checks with the project's definitions (`analyse`, `grade`, `card`), and the MCP server over them; the add-on's cache read through a read-only overlay |
| `export.py`, `dashboard.py` | Your games as PGN, with the annotate stage's grades and evaluations; the statistics page (inline SVG) |
| `daemon.py` | `knightly daemon`: the stages but manage in a process of their own, on the add-on's folder |
| `update.py` | `knightly update`: the stages in turn until nothing is left (or the time or the cards run out); the puzzle records stand in for a collection; the notes come back as specs |
| `follow.py` | The solution tree under a puzzle's answers: both sides' good moves followed until a stop (decided, drawn, a Stockfish mate, a small gap, game over), and the decision positions found on the way; each becomes a note (`stages/build.py`, deepest first) |

`data/openings.tsv` is Lichess's [chess-openings](https://github.com/lichess-org/chess-openings) table (CC0), stored as the position each named line reaches (FEN without move counters), so transpositions are recognised.

`tests/fixtures/generated_note.pgn` is a golden file that the card's own tests also parse (`card/test/generated.test.ts`). After a deliberate format change, regenerate it with `UPDATE_GOLDEN=1 python -m unittest discover -s tests` and run `npm test` in `card/`.
