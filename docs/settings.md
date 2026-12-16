# Settings

This page lists the add-on's settings. There are two places for them: the **settings window** controls how cards are made, and the **⚙ on a card** controls how a card behaves while you review.

> **Related articles:** [Getting started](getting-started.md) · [Reviewing cards](reviewing-cards.md) · [How cards are made](how-cards-are-made.md)

https://github.com/user-attachments/assets/79c7fb0c-66c0-4d00-b544-30aeeb216490

*The settings window and the ⚙ on a card (41 s, with sound). [MP4 file](video/settings.mp4).*

## Settings window

Open **Tools → Knightly Review → Settings…**. Each page has a short explanation at its top. **Games** and **Puzzles** come first; the pages under **Advanced** are Engine, Annotating, Which mistakes, Other players and Notes in Anki. The window says which starting profile your settings match (see [Starting profiles](#starting-profiles)), or **Custom** when you changed some of the values a profile sets.

![The add-on settings window](img/addon-settings.png)

### Games

| Setting | Default | What it does |
|---|---|---|
| Accounts | none | Lichess and Chess.com usernames, each marked as yours or as another player's (a master, a rival, someone to compare with). Puzzles come from your games. |
| Lichess login | logged out | Optional. Logging in makes downloads faster. Your password stays on lichess.org. |
| PGN files | none | PGN files, or folders of them, to read games from. Games where one of your names plays become puzzles like your online games. |
| Look back | 90 days | How far back to fetch games. **All time** fetches everything; raising it later downloads the older games on the next update. |
| Time controls | all | Which time controls to fetch. |
| Rated games only | off | Leave casual games out. |
| Fetch new games | when Anki starts, and every 6 h | `0 h` fetches only at start and when you press **Update now**. |
| Export games to | off | After new games arrive, every account's games are written there as PGN. |
| Email for Chess.com | empty | Optional. Sent with Chess.com downloads, as Chess.com asks of programs using its API, and nowhere else. |

### Puzzles

| Setting | Default | What it does |
|---|---|---|
| Deck | Knightly Review | Where the new cards go. |
| New cards to keep in reserve | 1 day | New cards are made as the deck needs them: today's new cards (the deck's new cards per day, less the ones studied today and the ones still waiting), plus this many days more. The window shows what that means for your deck now. |
| Time per run | 10 min | Engine time for confirming puzzles and making their cards each time it runs. `0` = until the cards are found. |
| Which answers count | `!!`, `□`, `!`, `!?` | The grades that count as a correct answer, on every device. See [Move grades](move-grades.md#what-counts-as-an-answer). |

### Engine (Advanced)

| Setting | Default | What it does |
|---|---|---|
| Stockfish | found automatically | **Change…** opens the Stockfish window (see [Installation](installation.md#installing-stockfish)). |
| Threads | half the CPU cores | CPU threads for the engine. |
| Hash (RAM) | 64 MB | Memory for Stockfish's hash table. More helps deeper searches. |
| Maia-3 (optional) | off | Lets the estimated Elo of a game (for the rule that skips games above an Elo) come from your moves instead of the average centipawn loss. **Download** fetches the 5M model and the library it runs with (66 MB, 150 MB on disk). |

### Annotating (Advanced)

| Setting | Default | What it does |
|---|---|---|
| Full search depth | 13 | Positions that may hold a puzzle are searched to this depth, every move scored. Higher is more accurate and slower. |
| Good move: within | 3 % | A move this close to the best (in win rate) counts as a correct answer. |
| Inaccuracy from | 5 % | A move losing this much or more is an inaccuracy (`?!`). Between a good move and this is normal play: no mark. |
| Time per run | 10 min | Engine time for each annotating run after new games arrive. It carries on where it stopped. |
| Keep annotating in the background | off | Low priority, while Anki is open, so the next update adds puzzles right away. Keeps Stockfish busy: battery, heat and fan noise. |
| Add the grades and evaluations to the exported games | on | Each annotated move in the PGN export gets its grade and its `[%eval]`, which Lichess and ChessBase draw as a graph. |

### Which mistakes (Advanced)

| Setting | Default | What it does |
|---|---|---|
| A puzzle loses more than | 10 % | A move must lose more than this much win rate against the best move to become a puzzle. |
| Also my opponents' mistakes | off | Make cards from your opponents' mistakes, played from their side. |
| Puzzles per game, at most | 3 | The most puzzles one game gets, its biggest mistakes first. |
| … of them in the opening, middlegame, endgame | 1 each | `0` = none, `no limit` = no cap for that phase. |
| Games that get no puzzles | none | Skip games you won, or played above an accuracy or an estimated Elo, or below an average centipawn loss, combined with any/all. |

A puzzle also needs a clear answer: no other move may lose between a good move and `clear_gap` (10 %, in the add-on's config). See [config.md](../addon/knightly_review/config.md).

### Other players (Advanced)

Guess-the-move cards from the games of the accounts marked as another player's.

| Setting | Default | What it does |
|---|---|---|
| New cards per run | 5 | `none` = no guess cards. |
| Their moves per card | 3 | Their moves you play on one card. |
| From half-move | 8 | Earlier positions are everyone's. |
| Compare them with you in the statistics | off | Annotates their moves too, so [Statistics](tips.md#see-what-you-keep-getting-wrong) can compare. More engine time. |

### Notes in Anki (Advanced)

What happens to the Knightly notes already in your collection. Rescheduling is left to you.

| Setting | Default |
|---|---|
| Keep them up to date | on |
| Replace their `knightly::` tags when they are written again | on |
| Suspend notes from older versions that can no longer be kept up to date | off |

## Card settings

Open **⚙** on a card. These change how a card plays on this device or, with **Save for all devices**, on every device that syncs.

![The card's settings](img/card-settings.png)

| Section | Setting | Default | What it does |
|---|---|---|---|
| Start of the card | Show the game | Last move only | Or replay the full game, at a speed you set. |
| After answering | Then | Show the back and grade automatically (new collections; older ones show the back) | Or show the back, or stay on the front. |
| | Wait before showing the back / before grading | 0.8 s / 1.5 s | Any tap or key cancels the automatic grade. Collections that had the note type before keep their own values (showing the back after 1.2 s, no automatic grade). |
| | Grade when solved / with hints / when failed | Good / Hard / Again | |
| Answers | Moves that count as correct | `!!`, `□`, `!`, `!?` | |
| | Also accept normal moves (no mark) | off | Moves between a good move and an inaccuracy. |
| | Forced mates: only the fastest mate counts | off | |
| | Guess the move: only their move counts | off | On cards from another player's games. |
| | Hints | on | The Hint button on the first move, and in a play-out the move that kept the advantage when you slip. Either counts as a hint for the grade. |
| | Opponent's reply delay | 0.4 s | |
| Timed puzzles | Time limit on the puzzle | off | The clock runs while you think, not during the opponent's reply. |
| | Time to solve / When time is up / Show the clock | 30 s / just show the time / on | Out of time can do nothing, fail the card, or grade a slow solve lower. |
| Play it out | Play the position out after the first move | on (new collections) | See [Reviewing cards](reviewing-cards.md#play-out). |
| | Your moves | 6 | For notes that don't set their own length. |
| | Advantage you may give away | 10 points of win% | A move leaving you further than this below your best so far is a miss. |
| Evaluation | Show the engine evaluation | on | |
| | Also at the puzzle position | off | Gives hints away. |

All keys are listed in the [card's README](../card/README.md#settings).

## Starting profiles

The welcome window asks you to start with a profile. It writes the settings below when you save; a value you changed from its default is kept.

| Profile | Differs from the defaults |
|---|---|
| **Casual** | 1 puzzle per game, 0.5 days of reserve, 2 guess cards per run; the card grades itself, with hints. |
| **Serious** | The defaults. |
| **Coach** | Up to 6 puzzles per game, no per-phase limit, 2 days of reserve, 10 guess cards per run; your opponents' mistakes and the comparison in the statistics on; the card shows the back and waits for you to grade, shows the clock and the evaluation at the puzzle position, and counts only the fastest forced mate. |

## See also

- [Move grades](move-grades.md)
- [Troubleshooting](troubleshooting.md)
