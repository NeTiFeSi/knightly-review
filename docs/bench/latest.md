# Benchmark 2026-12-04 (v0.2.1-76-g49a9444)

Machine: AMD Ryzen 5 5600GT with Radeon Graphics, 6 engine threads, Stockfish 19. Settings: a new user's defaults; small_base=mine.

| Player | Games | First card (new user) | First card after a game | Cards per game | Notes per mistake | Games with cards | Cold run | Finished | Trees cut |
|---|---|---|---|---|---|---|---|---|---|
| bench-400 | 30 | 89 s | 94 s | 2.9 | 1.1 | 20 | 274 min | yes | 5 |
| bench-850 | 30 | 115 s | 1266 s | 3.6 | 1.3 | 23 | 294 min | yes | 8 |
| bench-1000 | 30 | 69 s | 209 s | 3.4 | 1.2 | 24 | 246 min | yes | 3 |
| bench-1500 | 30 | 178 s | — | 3.7 | 1.3 | 22 | 399 min | yes | 6 |
| bench-2200 | 30 | 156 s | 164 s | 3.9 | 1.2 | 26 | 315 min | yes | 3 |
| bench-2400 | 30 | 114 s | — | 3.9 | 1.2 | 24 | 337 min | yes | 5 |
| bench-2950 | 30 | 107 s | — | 3.7 | 1.2 | 17 | 458 min | yes | 6 |
| bench-3450 | 30 | 101 s | 1 s | 3.5 | 1.3 | 18 | 396 min | yes | 5 |

- **First card (new user)**: seconds from an empty cache to the first note, all games but the newest.
- **First card after a game**: seconds from adding the newest game to the first note made from it (— when that game gives no puzzle).
- **Notes per mistake**: notes made for each mistake of the games (the mistake's note and its solution tree's).
- **Trees cut**: solution trees stopped by the benchmark's tree limit (5.0 min; the notes found by then are made).
- Timings compare only between runs on the same machine.
