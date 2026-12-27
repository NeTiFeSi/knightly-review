# Knightly Review

Annotates your own Lichess and Chess.com games with Stockfish and Maia-3, gives you an Anki card for each of your mistakes, and compares how you play with how your opponents do. Everything runs on your computer (and your phone); no account, no server, no language model.

![Solving a card: a move on the front, the annotated game on the back, then the position played out against Maia-3](docs/media/review.gif)

## What you get

### A card for every mistake

The front is the position before your mistake. Play a move: it is checked against the good moves. If you are stuck, ask for a hint.

![The front of a card](docs/media/front.png)

The card opens with the opponent's last move, and *Replay* shows the last three moves of the game before the position. Moves and answers have sounds, which the speaker button on both sides of the card turns off and on. A good move found at the first try, without the hint, gets a message:

- *Played like a 2200!*: 2200 is the lowest rating, above yours, at which Maia-3 finds the move the likeliest. It is on the scale of the site and time control the game was played at.
- *Played like a machine!*: Stockfish's best move, which Maia-3 gives under 10 % at every rating up to 2600.
- *+42% accuracy*: for the other moves, how much more accurate the move is than the one you played in the game, by Lichess's accuracy of a move.

*⚙* sets the volume and turns the messages off.

Beside the players' names are the pieces each has captured up to the position on the board, and who is ahead in material. *⚙* turns them off, for those who would rather count themselves.

The back is the whole annotated game, opened at the mistake, with Stockfish's and Maia-3's evaluation bars, arrows on the good moves and on the one you played, and a suggested grade in the colour of Anki's button for it:

| You | Suggested |
| --- | --- |
| found more than one good move, without the hint | Easy |
| found a good move without the hint | Good |
| found a good move after the hint | Hard |
| found none, or only after wrong tries | Again |

![The back of a card](docs/media/back.png)

Stockfish and Maia-3 analyse any position you look at, on desktop and on AnkiDroid. *SF arrows* and *Maia arrows* choose whose moves are drawn: those Stockfish finds good, and those Maia-3 expects from players of that rating, with a purple outline. The colour of an arrow says how good the move is, its width how many players of that rating make it: a thin green arrow is hard to find, a wide red one a tempting mistake. The move played in the game is dashed. *Threats* adds what the side that is not to move would win by a move now, with striped arrows. On desktop you can also write comments and save moves to the game; when you leave the card without saving, you are asked, and the answer can be remembered for all cards. When the deeper analysis finds that your move was no mistake after all, its card is removed and the game's file loses the mark. If other games of yours reached the position, the card shows what you played there and how it went.

### The mistakes that teach most come first

You make more mistakes than you can learn, so new cards come in order of what they teach: mistakes that cost you much, that players at your rating can avoid, that you repeat, and that are recent. A mistake you made in several games comes once, early. You get at most one new card of each game a day.

For this the deck gets an options preset of its own, named *Knightly Review*, where you can change the rest as you like. Reviews keep the order you chose in Anki. Study the deck itself: when you study a deck above it, Anki uses that one's order. *Most useful mistakes first* in the settings turns it off.

### Play from here

Play the position out against Maia-3 at your opponent's rating, on the game's clocks, on desktop and AnkiDroid. Both evaluation bars follow the game, every move of both sides gets its mark, a big mistake of yours (20 % win chance or more) pauses the game, you can take back moves at any time on your turn or when the game has ended, and you can ask for a hint. Nothing of it is saved.

![Playing from a position against Maia-3, with a hint](docs/media/play.png)

### Statistics

*Tools → Knightly Review → Statistics*: how well you play, against opponents of your level, for each time class (bullet, blitz, rapid…).

- **What stands out:** what you do well, what is on par, and what costs you the most. A difference counts only when it is large enough to matter and unlikely to be chance.
- **Your score, accuracy and rating,** and the rating you play like, by Maia-3. Ratings are Lichess's or Chess.com's, whichever you play more on.
- **Opening, middlegame and endgame:** win chance lost, accuracy, errors and blunders, and how many errors were unexpected at your rating.
- **Tactics and chances:** brilliant moves and only moves found, mistakes punished, winning positions converted.
- **Clock:** errors by the time you spent on the move, and in time trouble.
- **More:** your rating by month, results by opening, and how you play each piece and square.

The first time, it reads all your games, which takes a while with thousands of them. After that it reads only the new and changed ones; after an update of the add-on it reads all of them once more.

![Statistics: what stands out, phases, tactics and clock (example numbers)](docs/media/statistics.png)

![Statistics: rating by month, openings and pieces (example numbers)](docs/media/statistics-more.png)

### One annotated PGN per game

Newest games first, in `~/Knightly Review`. They open in En Croissant, Scid, ChessBase or anything else that reads PGN. A file that exists is never annotated again, so you can edit it, and the cards follow. Moves you add after the end of a game do not count as moves of the game.

Version 0.4 gave the ratings in the comments of Chess.com games on Lichess's scale. The first update with a newer version puts them on Chess.com's. Files with something else in them, such as a second game, are left as they are.

## How a game is annotated

Scores are Stockfish's evaluation turned into expected score with [Lichess's win% formula](https://lichess.org/page/accuracy). Loss is measured against the best move.

| Mark | When |
| --- | --- |
| `?!` | loses 5–10%, or takes a longer path to a forced mate |
| `?` | loses 10–20%, or gives up a forced mate |
| `??` | loses over 20% |
| `!` | within 2% of the best move, when not every legal move is |
| `□` | the only move within 2%; every other move loses 10% or more |
| `!!` | a `□` that Maia-3 gives under 10% at your rating |
| `!?` | loses at most 5%, and the opponent's likely replies are mistakes |

A "good move" on the cards and in the statistics is one of the `!` moves (`!`, `□` or `!!`).

Every `?!`, `?` and `??` gets all the `!` moves as variations. Stockfish's best one is followed by the reply a player at your opponent's rating is most likely to make. On your mistakes, a comment says whether Maia-3 expects that mistake at your rating and, if so, from which rating it expects a good move instead. The ratings in the comments are on the scale of the site and time control the game was played at. Two more comments tell the game as a whole: one after the opening about how you came into it (rest, streak, rating, the opening), one on the last move about how it went (accuracy, mistakes, clock use). They are sentences filled in from the numbers.

## Install

**Anki (desktop):** get the add-on from [AnkiWeb](https://ankiweb.net/shared/info/208769069) or the `.ankiaddon` from [Releases](https://github.com/NeTiFeSi/knightly-review/releases), then open *Tools → Knightly Review → Settings*: enter your username, pick Stockfish (it can download it for you) and download Maia-3. The first games are annotated in the background; cards appear as they finish.

**AnkiDroid:** sync. The add-on puts Stockfish and Maia-3 in the collection's media (39 MB), so analysis and Play from here work there too. On the phone they never change a note.

**Without Anki**, to get only the PGN files (Python 3.11+):

```bash
pip install -e core onnxruntime numpy
```

```bash
knightly download-maia ~/.knightly-maia
```

```bash
knightly annotate --lichess YOUR_NAME --stockfish "$(command -v stockfish)" --maia ~/.knightly-maia/maia3_5m.onnx
```

A run can be stopped at any time; the next one goes on with the games that have no file yet.

## Licence

[AGPL-3.0-or-later](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md). Development: [CONTRIBUTING.md](CONTRIBUTING.md).
