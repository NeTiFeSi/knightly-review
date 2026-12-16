# AnkiWeb listing (text to paste at https://ankiweb.net/shared/addons)

Upload `knightly_review.ankiaddon` from the GitHub release to the existing add-on (code `208769069`), and paste
everything under "Description" as its description. AnkiWeb doesn't embed video: the picture is a link to it.

**Title:** Knightly Review: chess puzzles from your own games

**Support page:** https://github.com/NeTiFeSi/knightly-review/issues

**Tags:** chess, lichess, chess.com, stockfish, puzzles

**Supported versions:** Anki 25.07 and newer (`min_point_version` in `manifest.json` is 250700).

## Description

Your nightly chess reps, made from your own games.

[![Watch: from an empty Anki to the first review (2 min)](https://raw.githubusercontent.com/NeTiFeSi/knightly-review/master/docs/img/walkthrough.png)](https://github.com/user-attachments/assets/433cc2c4-7fa5-4f44-a7be-cdbac91b0a0f)

▶ [Watch it work: from an empty Anki to the first review (2 min)](https://github.com/user-attachments/assets/433cc2c4-7fa5-4f44-a7be-cdbac91b0a0f)

Knightly Review pulls your Lichess and Chess.com games, finds your mistakes with Stockfish, and turns the ones that
cost you the most wins into interactive Anki cards: openings, tactics and endgames. The card shows your game up to the
mistake and asks you to find a better move on a real board. Then you play the position out against a human-like
opponent, so you learn to keep the advantage, not only to find one move.

- **Your games, your mistakes.** Lichess and Chess.com, fetched in the background; new games are picked up
  automatically. Add other players (a master, a rival) for "guess the move" cards.
- **Judged by an engine.** Stockfish scores the moves, so accepted alternatives count and forced mates are respected.
  A move that lets the advantage slip gets a hint, and the play-out goes on.
- **Interactive cards.** Hints, move-grade badges, arrows you can draw, optional timed puzzles. The card grades itself
  if you like. Settings on the card sync to AnkiDroid, AnkiMobile and AnkiWeb through Anki's normal sync.
- **Easy to start.** A welcome window with three starting profiles (Casual, Serious, Coach) and a progress window
  with sample puzzles to play while the first update runs.
- **Organised.** Tags for phase, colour, time control, result, opening, severity and tactical motif.
- **Private.** Everything runs on your computer. The only network traffic is to Lichess, Chess.com and, if you ask for
  it, the Stockfish download.

Requires Stockfish. The add-on finds an installed one or can download the official build for you.

Documentation and videos: https://github.com/NeTiFeSi/knightly-review#readme

Free and open source (AGPL-3.0-or-later): https://github.com/NeTiFeSi/knightly-review

## Screenshots to upload (from `docs/img/`)

1. `front.png`: the card front
2. `back.png`: the back, with the graded moves and the game's arrows
3. `addon-settings.png`: the settings window
4. `progress.png`: the progress window

## Before submitting

- Install the exact `.ankiaddon` you will upload into the isolated test profile and play a card.
- Anki shows the numeric folder name for AnkiWeb installs, so check that the card, settings and update all work from it.
