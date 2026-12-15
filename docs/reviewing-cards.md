# Reviewing cards

This page explains what a card asks of you, how it grades your moves, and what the back shows.

> **Related articles:** [Getting started](getting-started.md) · [Settings](settings.md#card-settings) · [Move grades](move-grades.md) · [Mobile](mobile.md)

## The front

The card shows your game up to the mistake and asks for a better move. Right-click and drag on the board to draw your own arrows while you think; the card draws its own arrows too (the best move in green, your rejected move in red).

![The front of a card: the position before your mistake, with two arrows drawn by hand](img/front.png)

![Drawing arrows on the board with the right mouse button](img/draw-arrows.gif)

## Answering

Move a piece on the board. Moves marked `!!`, `□`, `!` or `!?` are accepted; see [Move grades](move-grades.md).

Get stuck and the **Hint** button helps: a text hint if the card has one, then the piece to move.

![A hint](img/hint.png)

Play the wrong move and the card shows the best one:

![A wrong move: yours in red, the best in green](img/wrong-move.gif)

Play the right moves and the puzzle is solved:

![Solving a puzzle](img/solve.gif)

## Play-out

With **Play it out** on (⚙; on by default for new collections), a correct first move doesn't end the puzzle. You play the position out against Maia-3, a human-like opponent at your game's rating. Stockfish lite judges each of your moves against the best winning chance you have had so far.

- One slip is forgiven. Two in a row fail the card, after the card looks again at them with a longer search.
- On the first slip the card says so and shows the move that kept the advantage. That counts as a hint.
- The play-out is solved when you complete your moves (3 to 10, depending on the position), when Maia-3 rates the game won for a player of your rating, or when you mate.
- If the engines stop during the play-out, the card ends there and counts as solved: your first move was right, and the failure is not yours.

> [!NOTE]
> Both engines run inside the card, on Anki desktop and on AnkiDroid. Their files (about 39 MB) go in the collection media. Without them the card plays as it would with the setting off.

## Grading

By default the card grades itself once the puzzle is over: **Good** when solved, **Hard** with a hint (a play-out slip's hint included), **Again** when missed. The back shows 0.8 s after the puzzle ends, and the grade follows 1.5 s later; tap anywhere to stay and grade yourself.

The first time it waits 5 s, with a line that says where to turn it off (⚙ → Then).

## The back

The back lists the alternatives, each graded with its line, with arrows for your move and the best one:

![The back of a card: graded alternatives, with arrows for the game move and the best move](img/back.png)

Where a line ends, the card says why (a decided game, a draw, a mate Stockfish sees, or several equally good moves). It also shows stats from your games, like an opening explorer: in how many of your games the position came up, how they ended, and the moves played from it.

## Dismissing a puzzle

On Anki desktop the card's 🚫 button suspends its puzzle and keeps it (it is not made again), and the next card shows. See [Tips and tricks](tips.md#dismissing-and-deleting-puzzles).

## See also

- [Settings](settings.md#card-settings): everything ⚙ can change
- [Move grades](move-grades.md)
- [How cards are made](how-cards-are-made.md)
