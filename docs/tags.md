# Tags

Every note is tagged so you can search the browser or build filtered decks, for example `tag:knightly::phase::endgame` or `tag:knightly::severity::blunder`. Updates replace a note's `knightly::` tags and keep your own.

> **Related articles:** [Tips and tricks](tips.md) · [How cards are made](how-cards-are-made.md)

## Tag list

| Tag | Meaning |
|---|---|
| `knightly` | every note made by the add-on |
| `knightly::phase::opening` / `middlegame` / `endgame` | the game phase of the mistake |
| `knightly::site::lichess` / `chesscom` | where the game was played |
| `knightly::color::white` / `black` | the side you played |
| `knightly::time::blitz`, `rapid`, … | the time control |
| `knightly::result::win` / `draw` / `loss` | how the game ended for you |
| `knightly::rated` / `knightly::casual` | rated or casual |
| `knightly::opening::<family>` | the opening, e.g. `sicilian-defense` |
| `knightly::severity::blunder` / `mistake` / `inaccuracy` | the grade of the move you played: `??`, `?` or `?!` |
| `knightly::motif::<motif>` | a tactical motif of the best move, e.g. `fork`, `pin`, `back-rank-mate`, `mate-in-2` |
| `knightly::opponent` | the card comes from an opponent's mistake |
| `knightly::guess`, `knightly::player::<name>` | a guess-the-move card from another player's games |
| `knightly::clock::low` | the move was played low on time (under 30 s, or a tenth of the starting time when that is less) |
| `knightly-repeated` | you repeated this mistake in a newer game |
| `knightly-dismissed` | you dismissed the puzzle with 🚫 |

## The key tag

Each note also has one **key tag** that lets the next update find it again: `knightly::puzzle::<ply>-<position hash>`.

> [!WARNING]
> Leave the key tag alone, or the next update makes the note again.

Notes made by earlier versions (one per game, opening or motif) are not touched or deleted; their positions are not offered again.
