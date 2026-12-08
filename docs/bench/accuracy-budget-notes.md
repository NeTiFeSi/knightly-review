# Accuracy budget (#93): findings and decision

Generated tables: [accuracy-budget.md](accuracy-budget.md) (depths 10–20 against 20) and
[accuracy-budget-ref24-sample10.md](accuracy-budget-ref24-sample10.md) (20 against 24, 10 roots per level). This note
gathers what the tables don't show: the first run's timings, the checks with other engines, and the decision.

## Decision

- A puzzle loses more than **10** points (`min_loss`, was 3).
- A puzzle needs a **clear answer** (`clear_gap` = 10, new): no other move loses more than `good_move` (3) and less
  than 10 points. The punishment card follows the same rule.
- `sf_depth` stays **13**.
- The criterion is **same teaching ≥ 98 % on the clear puzzles** (the reference's best move is accepted, and no move
  the reference calls ? or ?? is), not the same accepted set.

## Why not the exact accepted set

The accepted set doesn't converge with depth: it keeps changing on the moves near `good_move`.

| Comparison | Same accepted set | Same teaching |
|---|---|---|
| Depth 13 against 20 (133 roots) | 72.9 % | 95.5 % |
| Depth 16 against 20 | 78.2 % | 97.7 % |
| Depth 20 against 24 (30 roots) | 66.7 % | 93.3 % |
| Lc0 (BT4, 5000 nodes a move) against Stockfish 20 | 59.4 % | 96.2 % |

At depth 16, 27 of the 40 moves that change sides lose 1.5 to 4.5 points at depth 20: the good-move line. A higher
`min_loss` changes nothing here: all 133 roots already lose ≥ 10 at depth 20 (the per-game quotas take the biggest
mistakes).

On the clear puzzles every comparison agrees: depth 13 and Lc0 both teach what depth 20 does on 98.7 % (77 roots
clear at depth 20 when this was measured; the root searched again since makes 78 in the table); applied at depth 13 itself, the rule keeps 81 of 134 roots at 98.8 % (the generated table; the
one root whose depth-20 search had stopped at 14 was searched again by a later run).

## Time of the full search (first run, cold cache, 6 threads, Ryzen 5 5600GT)

| Depth | All | 850 | 1500 | 2200 |
|---|---|---|---|---|
| 10 | 0.41 s | 0.33 s | 0.47 s | 0.44 s |
| 13 | 5.66 s | 7.09 s | 3.91 s | 5.96 s |
| 16 | 19.15 s | 21.33 s | 16.5 s | 19.6 s |
| 20 | 45.52 s | 44.61 s | 45.85 s | 46.01 s |
| 24 (30 roots) | 124.3 s | 88.0 s | 126.3 s | 158.6 s |

The per-root timings were lost with the scratch logs; the script now keeps them next to each depth's cache.

## Other engines on the same roots

Chances of the side to move, wins + draws / 2, against Stockfish at depth 20:

| | Lc0 (BT4, GPU) | Maia-3 5M (value head, the level's Elo) |
|---|---|---|
| Correlation of the root's chances | 0.97 | 0.47 |
| Mean difference | 5.5 points | 23 points |
| Median loss of the played move (Stockfish: 49) | 40 | 3.6 |
| Also sees the played move losing ≥ 10 | 98 % | 23 % |

Lc0 confirms the mistakes; Maia's value head (no search) misses most of them, so it isn't a judge of whether a
mistake matters (relevant to #87's "decided for humans" rule, which uses Maia).
