# Card

The Anki card: the position before your mistake on the front (your move is checked against the `!` moves), the annotated game on the back. No network. `dist/_knightly_game.js` is the card; `dist/_kr_mobile.js` runs Stockfish and Maia-3 where there is no add-on (AnkiDroid) and is loaded only there.

```bash
npm ci
npm test
npm run format
npm run build   # dist/_knightly_game.js and the templates
```

In `src`, `main.ts` mounts `front.ts` or `back.ts`, which share `frame.ts` (the players, the board, the status line). `play.ts` is *Play from here*. `moves.ts` (the game), `match.ts` (a game being played), `position.ts` and `nags.ts` are plain rules without DOM; `message.ts` has what the add-on sends. `mobile/` is the second script. Both templates come from `templates/card.html`.
