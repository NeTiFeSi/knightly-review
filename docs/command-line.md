# Command line

Most people never need this page. The `knightly` package behind the add-on has a command line for running work outside Anki and for checking the engine.

> **Related articles:** [How cards are made](how-cards-are-made.md) · [Tips and tricks](tips.md)

## Setting it up

Install it from a clone of the repository (Python 3.11 or newer):

```sh
git clone https://github.com/NeTiFeSi/knightly-review.git && cd knightly-review/core
python -m venv .venv && .venv/bin/pip install -e .
```

## Other commands

| Command | Does |
|---|---|
| `python -m knightly engines` | lists the Stockfish builds found on this computer |
| `python -m knightly install-options` | shows how this system's package manager installs Stockfish |
| `python -m knightly download-stockfish DIR` | downloads the official Stockfish build into `DIR` |
| `python -m knightly update --lichess USER --chesscom USER` | fetches, analyses and writes the notes as JSON, with no Anki |

## The daemon

`knightly daemon` fetches games, annotates them and makes puzzles while Anki is closed:

```sh
python -m knightly daemon --addon <your addons21 folder>/<Knightly Review's folder>
```

It uses the add-on's settings (read again when they change), cache and Lichess login, and puts the notes it makes where the add-on picks them up as Anki opens. Only one of the two runs the stages at a time, and the add-on comes first: when Anki opens, the daemon stops after its current search and waits until Anki closes.

> [!NOTE]
> Notes already in Anki are only changed or suspended by the add-on.

## Engine checks over MCP

For developers. From a clone of the repository, `pip install -e 'core[mcp]'`, then `python -m knightly mcp --addon <folder>` answers `analyse`, `grade` and `card` from an MCP client with the project's own definitions: win rate from WDL, the NAGs of the cards, and a card's position graded again at another depth with the differences. It reads the add-on's cache without writing to it, runs Stockfish on 2 threads, and says so when the add-on's engine is busy. The add-on doesn't need it.

## Statistics

`python -m knightly stats --addon <folder>` writes the same page as **Tools → Knightly Review → Statistics**.

## See also

- [core's README](../core/README.md): every command and option
- [CONTRIBUTING](../CONTRIBUTING.md)
