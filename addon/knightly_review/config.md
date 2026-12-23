Use **Tools → Knightly Review → Settings…** instead of editing this by hand.

- `accounts`: you, as a list of `{"source": "lichess" | "chesscom" | "pgn", "name": ...}`. A `"pgn"` name is your name as the headers of your PGN files write it.
- `pgn_paths`: PGN files with your games, or folders of them.
- `pgn_dir`: where the annotated games are written, one file per game (empty: `~/Knightly Review`). A file that exists is never written again: edit it in any chess program and the cards follow.
- `contact_email`: optional; sent to Chess.com with each request, as its API asks.
- `stockfish_path`, `maia_model`: the engine and the Maia-3 model. Both are required.
- `depth`: Stockfish's search depth. `threads`: Stockfish's threads (0 = all CPU cores but one). `hash_mb`: Stockfish's hash memory in MB.
- `history_days` (0 = all time), `time_classes`, `rated_only`: which games count.
- `deck`: where new cards go.
- `order_new_cards`: whether that deck shows new cards in the order of what teaches most, one of each game a day. It gets an options preset of its own for that.
- `update_on_startup`, `update_every_hours` (0 = only when you ask): when new games are fetched and annotated.

The Lichess login token is kept in `user_files/secrets.json`, not here.
