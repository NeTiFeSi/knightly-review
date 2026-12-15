# Tips and tricks

Short recipes for getting more out of the cards.

> **Related articles:** [Tags](tags.md) · [Settings](settings.md) · [Reviewing cards](reviewing-cards.md)

## Study one kind of mistake

Every note is tagged (see [Tags](tags.md)). In the browser, search for `tag:knightly::phase::endgame` or `tag:knightly::severity::blunder`, or build a filtered deck from the same search.

## Dismissing and deleting puzzles

> [!WARNING]
> Deleting a puzzle card does not remove the puzzle: it is made again at the next update.

To get rid of a card you don't want, press 🚫 on the card (Anki desktop only; on a phone, suspend it in the card browser). It suspends the puzzle and keeps it, so it is not made again, and the next card shows. Dismissed puzzles don't count toward a game's limit, so the next mistake takes their place.

To undo, remove the tag `knightly-dismissed` and unsuspend the note in the browser.

## See what you keep getting wrong

**Tools → Knightly Review → Statistics** shows how the engine judged your moves: inaccuracies, mistakes and blunders per 100 moves by month, by phase and by time control; your most played openings with your score; results by colour; and how many puzzles are made and waiting. It also has a "Trained positions" table by month. **Save as HTML…** keeps a copy.

## Export your games

**Tools → Knightly Review → Export games…** writes your stored games as annotated PGN, with each move's grade and evaluation, which Lichess and ChessBase draw as a graph. Set an export folder in the settings to have it written after every update.

## Let it run while Anki is closed

`knightly daemon` fetches games, annotates them and makes puzzles while Anki is closed. See [Command line](command-line.md).
