# Move grades

Every move on the back of a card has a grade, the standard chess annotation symbol (a NAG). The grade is how much win rate the move loses against the engine's best move. "Win rate" is the engine's expected score: wins plus half the draws, from its win/draw/loss estimate.

> **Related articles:** [Reviewing cards](reviewing-cards.md) · [Settings](settings.md) · [How cards are made](how-cards-are-made.md)

## Grades

| Grade | Name | Meaning |
|---|---|---|
| `!!` | brilliant | the only good move, and it sacrifices material |
| `□` | only move | the only good move, and not a sacrifice |
| `!?` | interesting | a good move that gives up material, while another move is good too |
| `!` | good | any other good move: within **Good move** (3 % by default) of the best |
| `?!` | inaccuracy | not a good move; loses 5–10 % (the `inaccuracy` setting is where it starts) |
| `?` | mistake | loses 10–20 % |
| `??` | blunder | loses more than 20 % |

## What counts as an answer

- By default, `!!`, `□`, `!` and `!?` are accepted as answers; `?!`, `?` and `??` fail the puzzle.
- A move that loses a little more than a good move (between **Good move** and `inaccuracy`: 3–5 % by default) gets no mark: normal play, never a puzzle of its own, and not accepted by default. The card says something better was available. Turn on `acceptNeutral` to accept it.
- Change which grades count with `acceptNags` ([card's README](../card/README.md#settings)).
- When the best move mates by force, a good move is one that keeps a forced mate, however long. A move that gives the mate up is `?!` at best, even if the engine still calls the position won. Turn on `strictMate` to accept only the fastest mate.

## Sacrifices

A *sacrifice* is a move that, once the captures after it are over, leaves at least 2 points of material (pawn 1, knight and bishop 3, rook 5, queen 9) below what you have now and below the move that keeps the most. A small built-in search counts it (captures and promotions only; checks that may follow are not followed), not Stockfish.

## Evaluations

The numbers beside moves (`+2.4`, `#3`) are the engine's eval from White's point of view; `#3` is mate in 3.
