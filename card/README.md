# Card

The Anki card: the position before your mistake on the front (your move is checked against the `!` moves), the annotated game on the back. No network. `dist/_knightly_game.js` is the card; `dist/_kr_mobile.js` runs Stockfish and Maia-3 where there is no add-on (AnkiDroid) and is loaded only there.

```bash
npm ci
npm test
npm run build   # dist/_knightly_game.js and the templates
```
