# Troubleshooting

Each entry reads: symptom, cause, what to do. Report anything that is not here in the [issue tracker](https://github.com/NeTiFeSi/knightly-review/issues).

> **Related articles:** [Installation](installation.md) · [Getting started](getting-started.md) · [Mobile](mobile.md)

## Stockfish is not found

Stockfish is required. Open **Tools → Knightly Review → Settings…**, go to the **Engine** page and press **Change…**. In the Stockfish window press **Check again**, or **Download Stockfish for me**, or install it with your package manager (see [Installation](installation.md#installing-stockfish)).

## No cards appear after the first update

The first update analyses your games in the background and takes a few minutes. Anki stays usable; the progress window shows how far it is. Cards appear in the **Knightly Review** deck as they are found.

If it finishes with none, check that your username is spelled as on the site and that **Look back** reaches your recent games. Games you won, or played above the accuracy set in `skip_rules`, can be left without puzzles on purpose.

## New Chess.com games don't show up

Chess.com refreshes its game lists only a few times a day, so new games can take a few hours to appear.

## A puzzle I deleted came back

Deleting a card does not remove the puzzle; it is made again at the next update. Dismiss it with 🚫 instead, or suspend it. See [Tips and tricks](tips.md#dismissing-and-deleting-puzzles).

## The card does not play out the position

The play-out needs its engine files (about 39 MB) in the collection media. The add-on puts them there when it creates the note type, or when the setting is saved for all devices. A collection made before the play-out existed keeps the setting off: turn **Play it out** on in ⚙. Without the files, the card plays as it would with the setting off.

## An update takes a long time

Annotating a position takes under a tenth of a second on average (a whole game, a few seconds), but the full search of a suspect position does not: on a 10-thread desktop about 4 s at depth 13, about 20 s at depth 16 and about 27 s at depth 18 (the hardest positions take over a minute), and fewer threads are slower still. Updates carry on where the last one stopped, and every search is cached.

## The card shows old settings or an old layout

Anki caches the rendered card. After the add-on changes the card templates, close the deck and open it again. A setting changed with ⚙ applies to that device only; press **Save for all devices** to write it for every device that syncs.

## Known limitations

- Needs Anki 25.07 or newer on a computer. Cards are made on the computer only.
- The author develops and tests on Linux. The core's unit tests also run on Windows and macOS in CI, but the add-on's windows have not been tried by the author there. Please report problems.
- Tested on AnkiDroid 2.25. AnkiMobile and AnkiWeb get the cards through sync and have not been tested by the author.
- Only Stockfish is supported as an engine on the desktop.
