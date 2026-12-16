# knightly-review

Your nightly chess reps, made from your own games. knightly-review pulls your Lichess/Chess.com games, finds your mistakes with an engine, and turns the ones costing you the most wins into interactive Anki cards: openings, tactics and endgames.

https://github.com/user-attachments/assets/433cc2c4-7fa5-4f44-a7be-cdbac91b0a0f

*From an empty Anki to the first review, in two minutes (with music, no words). [MP4 file](docs/video/full-walkthrough.mp4).*

## Install

You need [Anki](https://apps.ankiweb.net/) 25.07 or newer on a computer (Windows, macOS or Linux). Cards are made on the computer, and reach AnkiDroid, AnkiMobile and AnkiWeb through normal Anki sync.

1. In Anki, open **Tools → Add-ons → Get Add-ons…**, paste the code `208769069` and restart Anki.
2. In the welcome window, enter your Lichess and/or Chess.com username and pick a starting profile.
3. Check that Stockfish was found (the window can download it for you), and save. New cards appear in the **Knightly Review** deck.

Details, other ways to install and Stockfish for each system: [Installation](docs/installation.md).

## Documentation

- [Getting started](docs/getting-started.md): the welcome window, the first update and a daily routine
- [Reviewing cards](docs/reviewing-cards.md): answering, hints, the play-out and the back of a card
- [Settings](docs/settings.md) · [Move grades](docs/move-grades.md) · [Tags](docs/tags.md)
- [How cards are made](docs/how-cards-are-made.md)
- [Mobile](docs/mobile.md) · [Tips and tricks](docs/tips.md) · [Troubleshooting](docs/troubleshooting.md)
- [Command line](docs/command-line.md)

All pages are listed in [docs/README.md](docs/README.md).

## Build from source

You need Python 3.11+ and Node.js 24+.

```sh
git clone https://github.com/NeTiFeSi/knightly-review.git && cd knightly-review
(cd card && npm ci && npm run build)     # the card bundle and templates
python3 addon/build.py                   # addon/dist/knightly_review.ankiaddon
```

Command-line use, tests and the development setup are in [CONTRIBUTING.md](CONTRIBUTING.md); changes are listed in [CHANGELOG.md](CHANGELOG.md). The pictures in the documentation come from real Anki: `node card/e2e/screenshots.mjs --anki` regenerates them (see [card/e2e/README.md](card/e2e/README.md)).

## Licence

GNU Affero General Public License v3 or later (see `LICENSE`). The motif tagger in `core/knightly/cook.py` and `cookutil.py` is ported from [lichess-puzzler](https://github.com/ornicar/lichess-puzzler) (AGPL-3.0). Third-party code, data and artwork, and how the ported files differ from upstream, are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
