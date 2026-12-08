# Accuracy budget (#93), 2026-12-08 (v0.2.1-93-ge716e74-dirty)

Machine: AMD Ryzen 5 5600GT with Radeon Graphics, 6 engine threads, Stockfish 19. Card roots of the bench fixtures (#91), graded by the project's rules at each depth; depth 20 is the reference. ✓: at least 98 % (the criterion decided in #93).

1 root(s) left out: the reference search stopped short of its depth.

## Clear puzzles (no other move loses between good_move and 10 points)

As each depth sees them: the cards it would make, and how often they teach what the reference does.

| Level | Depth 10 | Depth 13 | Depth 16 | Depth 20 |
|---|---|---|---|---|
| All levels | 78/133 kept, 92.3 % ✗ | 80/133 kept, 98.8 % ✓ | 81/133 kept, 98.8 % ✓ | 77/133 kept, 100.0 % |
| bench-850 | 28/41 kept, 92.9 % ✗ | 25/41 kept, 100.0 % ✓ | 29/41 kept, 100.0 % ✓ | 27/41 kept, 100.0 % |
| bench-1500 | 23/43 kept, 91.3 % ✗ | 27/43 kept, 100.0 % ✓ | 24/43 kept, 100.0 % ✓ | 23/43 kept, 100.0 % |
| bench-2200 | 27/49 kept, 92.6 % ✗ | 28/49 kept, 96.4 % ✗ | 28/49 kept, 96.4 % ✗ | 27/49 kept, 100.0 % |

## Every card root

**All levels**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 133 | 64.7 % ✗ | 88.0 % ✗ | 91.7 % | 78.2 % | — |
| 13 | 133 | 72.9 % ✗ | 95.5 % ✗ | 95.5 % | 87.2 % | — |
| 16 | 133 | 78.2 % ✗ | 97.7 % ✗ | 98.5 % | 86.5 % | — |
| 20 (reference) | 133 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-850**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 41 | 70.7 % ✗ | 90.2 % ✗ | 100.0 % | 87.8 % | — |
| 13 | 41 | 75.6 % ✗ | 95.1 % ✗ | 100.0 % | 87.8 % | — |
| 16 | 41 | 85.4 % ✗ | 97.6 % ✗ | 100.0 % | 90.2 % | — |
| 20 (reference) | 41 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-1500**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 43 | 55.8 % ✗ | 88.4 % ✗ | 97.7 % | 74.4 % | — |
| 13 | 43 | 76.7 % ✗ | 100.0 % ✓ | 97.7 % | 90.7 % | — |
| 16 | 43 | 74.4 % ✗ | 100.0 % ✓ | 100.0 % | 88.4 % | — |
| 20 (reference) | 43 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-2200**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 49 | 67.3 % ✗ | 85.7 % ✗ | 79.6 % | 73.5 % | — |
| 13 | 49 | 67.3 % ✗ | 91.8 % ✗ | 89.8 % | 83.7 % | — |
| 16 | 49 | 75.5 % ✗ | 95.9 % ✗ | 95.9 % | 81.6 % | — |
| 20 (reference) | 49 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

## By phase

**bench-850 opening**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 26 | 61.5 % ✗ | 88.5 % ✗ | 100.0 % | 84.6 % | — |
| 13 | 26 | 69.2 % ✗ | 92.3 % ✗ | 100.0 % | 84.6 % | — |
| 16 | 26 | 80.8 % ✗ | 96.2 % ✗ | 100.0 % | 88.5 % | — |
| 20 (reference) | 26 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-850 middlegame**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 14 | 85.7 % ✗ | 92.9 % ✗ | 100.0 % | 92.9 % | — |
| 13 | 14 | 85.7 % ✗ | 100.0 % ✓ | 100.0 % | 92.9 % | — |
| 16 | 14 | 92.9 % ✗ | 100.0 % ✓ | 100.0 % | 92.9 % | — |
| 20 (reference) | 14 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-850 endgame**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 1 | 100.0 % ✓ | 100.0 % ✓ | 100.0 % | 100.0 % | — |
| 13 | 1 | 100.0 % ✓ | 100.0 % ✓ | 100.0 % | 100.0 % | — |
| 16 | 1 | 100.0 % ✓ | 100.0 % ✓ | 100.0 % | 100.0 % | — |
| 20 (reference) | 1 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-1500 opening**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 29 | 58.6 % ✗ | 93.1 % ✗ | 96.6 % | 72.4 % | — |
| 13 | 29 | 72.4 % ✗ | 100.0 % ✓ | 96.6 % | 89.7 % | — |
| 16 | 29 | 69.0 % ✗ | 100.0 % ✓ | 100.0 % | 86.2 % | — |
| 20 (reference) | 29 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-1500 middlegame**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 10 | 30.0 % ✗ | 70.0 % ✗ | 100.0 % | 70.0 % | — |
| 13 | 10 | 80.0 % ✗ | 100.0 % ✓ | 100.0 % | 90.0 % | — |
| 16 | 10 | 80.0 % ✗ | 100.0 % ✓ | 100.0 % | 90.0 % | — |
| 20 (reference) | 10 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-1500 endgame**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 4 | 100.0 % ✓ | 100.0 % ✓ | 100.0 % | 100.0 % | — |
| 13 | 4 | 100.0 % ✓ | 100.0 % ✓ | 100.0 % | 100.0 % | — |
| 16 | 4 | 100.0 % ✓ | 100.0 % ✓ | 100.0 % | 100.0 % | — |
| 20 (reference) | 4 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-2200 opening**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 21 | 61.9 % ✗ | 81.0 % ✗ | 66.7 % | 61.9 % | — |
| 13 | 21 | 66.7 % ✗ | 90.5 % ✗ | 85.7 % | 76.2 % | — |
| 16 | 21 | 61.9 % ✗ | 90.5 % ✗ | 95.2 % | 66.7 % | — |
| 20 (reference) | 21 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-2200 middlegame**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 24 | 75.0 % ✗ | 91.7 % ✗ | 87.5 % | 83.3 % | — |
| 13 | 24 | 70.8 % ✗ | 95.8 % ✗ | 91.7 % | 91.7 % | — |
| 16 | 24 | 91.7 % ✗ | 100.0 % ✓ | 95.8 % | 95.8 % | — |
| 20 (reference) | 24 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

**bench-2200 endgame**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 10 | 4 | 50.0 % ✗ | 75.0 % ✗ | 100.0 % | 75.0 % | — |
| 13 | 4 | 50.0 % ✗ | 75.0 % ✗ | 100.0 % | 75.0 % | — |
| 16 | 4 | 50.0 % ✗ | 100.0 % ✓ | 100.0 % | 75.0 % | — |
| 20 (reference) | 4 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | — |

- **Same accepted set**: the set of accepted moves (!!, □, !?, !) equals the reference's.
- **Same teaching**: the reference's best move is accepted, and no move the reference calls ? or ?? (a loss over 10 points) is; moves near the good-move threshold may come and go.
- **Played/best move's NAG**: the NAG of the move played in the game, and of the reference's best move, equals the reference's.
- **Mean time**: of the full search (every legal move), on the roots not already cached.
- 112 root/depth pairs disagree; they are listed in the JSON, to examine with the MCP server's `grade` (#115).
