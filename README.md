# Knightly Review

Annotates your own Lichess and Chess.com games with Stockfish and Maia-3, and gives you an Anki card for each of your mistakes.

## What you get

**One annotated PGN per game**, newest games first, in `~/Knightly Review`. It opens in En Croissant, Scid, ChessBase or anything else that reads PGN. A file that exists is never written again, so you can edit it.

**One Anki note per game, one card per mistake of yours.** The front is the position before the mistake: play a move, and it is checked against the `!` moves. The back is the annotated game, opened at the mistake. Edit the PGN and the card follows.

**Statistics**, in *Tools → Knightly Review → Statistics*: your moves against your opponents', by phase, colour, piece and square. Accuracy is Lichess's; precision is the share of moves that are not `?!`, `?` or `??`; recall is how often a `!` move was found, right after the opponent's `?` or `??`, in positions with only one or two `!` moves, and overall. Also how many of the good, single and brilliant moves on offer were found, how often a good move Maia-3 doesn't expect at your rating was played, errors per move, time used, and how often a won game was won and a lost one saved.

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

Every `?!`, `?` and `??` gets all the `!` moves as variations. On your mistakes, a comment says whether Maia-3 expects that mistake at your rating and, if so, from which rating it expects a good move instead. Stockfish's best one is followed by the reply a player at your opponent's rating is most likely to make (Maia-3); the tree stops there. The back of a card opens at the position before your mistake, with arrows on the good moves and on the one you played, each with Stockfish's and Maia-3's rank for it. On desktop Stockfish keeps analysing the position you are looking at, and you can play moves and write comments; a position with no moves yet gets Stockfish's and Maia-3's by itself. When you leave the card you choose whether to save them to the game. *Play from here* plays the position out against Maia-3, on the game's clocks and on AnkiDroid too: Stockfish's and Maia-3's evaluation bars follow the game, you can ask for a hint, every move of both sides gets its mark, and a mistake of yours pauses the game so you can take it back. Nothing of it is kept. Each game also gets two comments, in the PGN and on the card: one after the opening about how you came into the game (rest, streak, rating, how you have done in that opening) and one on the last move about how it went (accuracy, mistakes, clock use, the rating Maia-3 would guess for each player, whether the opponent's account still exists). If other games of yours reached the position, the card shows what you played there and how it went.

Comments are sentences filled in from those numbers. No language model is involved.

## Install

**Anki (desktop):** get the add-on from [AnkiWeb](https://ankiweb.net/shared/info/208769069) or the `.ankiaddon` from [Releases](https://github.com/NeTiFeSi/knightly-review/releases), then open *Tools → Knightly Review → Settings*: enter your username, pick Stockfish, download Maia-3. Cards are reviewed on any Anki, phones included. The add-on also puts Stockfish and Maia-3 in the collection's media (39 MB), so after a sync they run on AnkiDroid too; on the phone they only analyse and never change a note.

**Without Anki**, to get only the PGN files (Python 3.11+):

```bash
pip install -e core onnxruntime numpy
```

```bash
knightly download-maia --dir ~/.knightly-maia
```

```bash
knightly annotate --lichess YOUR_NAME --stockfish "$(command -v stockfish)" --maia ~/.knightly-maia/maia3_5m.onnx
```

A run can be stopped at any time; the next one goes on with the games that have no file yet.

## Licence

[AGPL-3.0-or-later](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md). Development: [CONTRIBUTING.md](CONTRIBUTING.md).
