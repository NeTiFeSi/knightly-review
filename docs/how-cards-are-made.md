# How cards are made

This page describes how a game becomes a card: what Stockfish does, which moves become puzzles, and what a note holds. The defaults suit most players; the settings in **Advanced** change this.

> **Related articles:** [Settings](settings.md) · [Move grades](move-grades.md) · [Tags](tags.md)

## Overview

```
core/      Python package `knightly`: fetch games, analyse, pick mistakes, write notes (no Anki imports)
addon/     the Anki add-on: settings, scheduling, writing notes; bundles core/ and python-chess
card/      the interactive card (TypeScript), built into one media file
```

- Games come from the Lichess API (incremental, one request at a time) and the Chess.com archive API (each finished month downloaded once; the current month re-checked with ETags).
- Stockfish does the analysis, always with win/draw/loss output (`UCI_ShowWDL`). "Win rate" everywhere means the engine's expected score: wins + draws / 2. Evals are cached in a SQLite file, shared by threads and processes.

## Annotating

Every position of your games is first searched with its two best lines (MultiPV = 2), game by game, newest first, both sides' moves. The search is streamed and stopped once the grades it implies stop changing (from depth 6 on, the same answer at two depths in a row), or at a forced mate, or at 4 million nodes. The move played is valued by its line or, when it isn't one of the two, by the position it leads to.

## Choosing the mistakes

Where a move you played looks like it loses more than half of `min_loss`, the position is searched in full: to *Stockfish depth* with one line per legal move (MultiPV = every move; with one line Stockfish prunes the moves it thinks are worse and only bounds their scores). The biggest losses go first.

A move becomes a puzzle when it loses more than `min_loss` (10 %) against the best move, is not a good move, and the answer is clear (`clear_gap`: near the good-move line the grades change with the search depth, so such positions are left out).

Each game gives its puzzles as soon as it is annotated completely, its biggest mistakes first, up to its limits (3 per game and one per game phase by default; `max_puzzles_per_game`). Games can also be left without puzzles: won games, or games played above a chosen accuracy, estimated Elo or below a chosen average centipawn loss (`skip_rules`).

> [!NOTE]
> The engine's WDL treats a position about 2 pawns up or down as already decided, so mistakes there barely register: puzzles come from the moments where the result was still in play.

## The notes

- **A review note** (the default): your whole game, annotated, with one card at one of your mistakes and the best line from there as a variation. There is no solution tree and no punishment card. The card judges the answer when you give it: see [Reviewing cards](reviewing-cards.md#answering).
- **Older notes** (made by earlier versions, or with the review notes off in the core's build settings) are one move and the reply to it. A note has at most two cards: find the best move at a position (the opponent's reply is shown), and punish the mistake (the best move that is not good; the position after it, where you find the punishing move). The punishment card is left out when the game is already decided there. With **Play it out** off, a solution tree under the mistake adds a note for each later position where you must find a move.
- A position that is a card already is never made again, whatever game or line reached it.
- The back shows **stats from your games**, like an opening explorer: in how many of your games the position came up, how they ended and, for each move played from it, how many games it was played in. Shown only for positions that came up in at least two different games, and refreshed on every update.
- **Similar positions** (same side to move, at most 2 squares different) don't get a note of their own. The first puzzle's note gets a comment for each correct answer instead, e.g. *"g6 would also be a good move if the white bishop on c4 was on b5"*.
- Optionally (off by default), your opponents' mistakes become cards too, played from their side.
- Guess-the-move cards come from other players' games: see [Settings](settings.md#other-players-advanced).

## Engines

The add-on bundles only pure-Python code (python-chess and the core), so one file installs on every OS. Stockfish is the only supported engine on the desktop. The card itself carries two small engines for the play-out (see [Reviewing cards](reviewing-cards.md#play-out)).

## See also

- [Settings](settings.md)
- [core's README](../core/README.md), [card's README](../card/README.md), [add-on's README](../addon/README.md)
