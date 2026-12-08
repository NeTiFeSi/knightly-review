# Accuracy budget (#93), 2026-12-06 (v0.2.1-93-ge716e74)

Machine: AMD Ryzen 5 5600GT with Radeon Graphics, 6 engine threads, Stockfish 19. Card roots of the bench fixtures (#91), graded by the project's rules at each depth; depth 24 is the reference. ✓: at least 98 % (the criterion decided in #93).

**All levels**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 20 | 30 | 66.7 % ✗ | 93.3 % ✗ | 90.0 % | 83.3 % | — |
| 24 (reference) | 30 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 124.3 s |

**bench-850**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 20 | 10 | 60.0 % ✗ | 90.0 % ✗ | 100.0 % | 90.0 % | — |
| 24 (reference) | 10 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 87.99 s |

**bench-1500**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 20 | 10 | 80.0 % ✗ | 100.0 % ✓ | 100.0 % | 90.0 % | — |
| 24 (reference) | 10 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 126.29 s |

**bench-2200**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 20 | 10 | 60.0 % ✗ | 90.0 % ✗ | 70.0 % | 70.0 % | — |
| 24 (reference) | 10 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 158.62 s |

## By phase

**bench-850 opening**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 20 | 10 | 60.0 % ✗ | 90.0 % ✗ | 100.0 % | 90.0 % | — |
| 24 (reference) | 10 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 87.99 s |

**bench-1500 opening**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 20 | 10 | 80.0 % ✗ | 100.0 % ✓ | 100.0 % | 90.0 % | — |
| 24 (reference) | 10 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 126.29 s |

**bench-2200 opening**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 20 | 9 | 55.6 % ✗ | 88.9 % ✗ | 66.7 % | 66.7 % | — |
| 24 (reference) | 9 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 157.13 s |

**bench-2200 middlegame**

| Depth | Roots | Same accepted set | Same teaching | Played move's NAG | Best move's NAG | Mean time |
|---|---|---|---|---|---|---|
| 20 | 1 | 100.0 % ✓ | 100.0 % ✓ | 100.0 % | 100.0 % | — |
| 24 (reference) | 1 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 172.01 s |

- **Same accepted set**: the set of accepted moves (!!, □, !?, !) equals the reference's.
- **Same teaching**: the reference's best move is accepted, and no move the reference calls ? or ?? (a loss over 10 points) is; moves near the good-move threshold may come and go.
- **Played/best move's NAG**: the NAG of the move played in the game, and of the reference's best move, equals the reference's.
- **Mean time**: of the full search (every legal move), on the roots not already cached.
- 10 root/depth pairs disagree; they are listed in the JSON, to examine with the MCP server's `grade` (#115).
