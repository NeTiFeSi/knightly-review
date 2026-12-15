# Command line

Most people never need this page. The `knightly` package behind the add-on has a command line for running work outside Anki and for checking the engine.

> **Related articles:** [How cards are made](how-cards-are-made.md) · [Tips and tricks](tips.md)

## The daemon

`knightly daemon` fetches games, annotates them and makes puzzles while Anki is closed:

```sh
python -m knightly daemon --addon <your addons21 folder>/<Knightly Review's folder>
```

It uses the add-on's settings (read again when they change), cache and Lichess login, and puts the notes it makes where the add-on picks them up as Anki opens. When Anki opens, the daemon stops after its current search and waits until Anki closes.

> [!NOTE]
> Notes already in Anki are only changed or suspended by the add-on.

## Engine checks over MCP

For developers. `python -m knightly mcp` (with `pip install knightly[mcp]`) answers `analyse`, `grade` and `card` from an MCP client with the project's own definitions: win rate from WDL, the NAGs of the cards, and a card's position graded again at another depth with the differences. It reads the add-on's cache without writing to it, runs Stockfish on 2 threads, and says so when the add-on's engine is busy. The add-on doesn't need it.

## Statistics

`python -m knightly stats --addon <folder>` writes the same page as **Tools → Knightly Review → Statistics**.

## See also

- [core's README](../core/README.md): every command and option
- [CONTRIBUTING](../CONTRIBUTING.md)
