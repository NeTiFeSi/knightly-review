# Settings

This page lists the add-on's settings. There are two places for them: the **settings window** controls how cards are made, and the **⚙ on a card** controls how a card behaves while you review.

> **Related articles:** [Getting started](getting-started.md) · [Reviewing cards](reviewing-cards.md) · [How cards are made](how-cards-are-made.md)

## Settings window

Open **Tools → Knightly Review → Settings…**. It is saved in Anki's add-on config. **Games** and **Puzzles** come first; Engine, Annotating, Candidates, Other players and Notes in Anki are under **Advanced**. The window says which profile your settings match (Casual, Serious or Coach), or Custom.

![The add-on settings window](img/addon-settings.png)

| Setting | Default | What it does |
|---|---|---|
| Lichess / Chess.com | empty | Whose games to fetch. Either can be empty. Logging in to Lichess (optional) makes downloads faster. |
| Look back | 90 days | How far back to fetch games. **All time** fetches everything; raising it later downloads the older games on the next update. |
| Stockfish: depth | 13 | The depth of the full search that confirms a puzzle (every legal move scored). Higher is more accurate and slower. |
| Stockfish: threads, hash | half the cores, 64 MB | CPU threads and RAM for the engine. |
| Deck | Knightly Review | Where the new cards go. |
| New cards per update | 10 | An update stops after this many new cards (between two notes, so it may go a little over). A mistake from a game can make several notes; if the limit stops one halfway, the next update finishes it. |
| Analysis per update | 10 min | …or after this much engine time (0 = until the cards are found). The next update carries on from there. |
| After the update | stop | **Keep analysing** keeps analysing, ply by ply, in the background, so the next update adds puzzles right away. **Keep adding cards** goes on with no per-update limit. Both run the engine at full load (heat, fan, battery). |
| Opponents' mistakes | off | Also make cards from your opponents' mistakes, played from their side. |
| Update when Anki starts / every | on / 6 h | Automatic updates while Anki is open. |
| Good move: within | 3 % | A move this close to the best (in win rate) counts as a correct answer. |

Not in the window, but in the add-on's config (**Tools → Add-ons → Knightly Review → Config**): `time_classes` (which time controls to fetch), `rated_only`, `min_loss` (what a move must lose to become a puzzle, default 10 %), `clear_gap` (a puzzle needs a clear answer: no other move loses between a good move and this, default 10 %). See [config.md](../addon/knightly_review/config.md) for every key.

## Card settings

Open **⚙** on a card. These change how a card plays, per device or, with **Save for all devices**, for every device that syncs.

![The card's settings](img/card-settings.png)

| Setting | Default | What it does |
|---|---|---|
| `intro` | `lastMove` | Animate the opponent's last move, or replay the whole game (`fullGame`). |
| `afterAnswer` | `flip` | After the puzzle: show the back, stay on the front, or flip and then grade by itself (`grade`: Good if solved, Hard with hints, Again if failed). |
| `hints` | on | The Hint button: a text hint if the card has one, then the piece to move. |
| `acceptNeutral` | off | Also accept normal moves: no mark, between a good move and an inaccuracy. |
| `guessOnlyGameMove` | off | On guess-the-move cards (another player's games), only the move they played counts. |
| `timed`, `timeLimit`, `timeAffects` | off, 30 s, nothing | A clock while you think. Out of time can do nothing, fail the card, or grade a slow solve lower. |
| `showEval` | on | The eval bar and numbers. |

All of them are listed in the [card's README](../card/README.md#settings).

## Starting profiles

The welcome window asks you to start with **Casual** (few cards, graded for you, with hints), **Serious** (the defaults) or **Coach** (many cards, with the clock and the evaluation shown). The profile's settings are written when you save.

## See also

- [Move grades](move-grades.md): which grades are accepted (`acceptNags`)
- [Troubleshooting](troubleshooting.md)
