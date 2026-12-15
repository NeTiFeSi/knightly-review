# Video: Solve a card

Storyboard for `docs/video/solve-a-card.mp4`. The video is made from this file: `node card/e2e/video.mjs solve-a-card` reads
the steps, speaks each narration with the synthetic voice, runs the action on the test Anki while it records the screen,
and joins picture, voice and captions. Change the text here and make the video again; see [Videos](README.md).

Each step is `- \`action\` — narration`. The action runs while the narration is spoken; the step ends when both are done.

## Steps

- `open-deck` — Every card is a position from one of your own games, where you made a mistake.
- `look` — The board shows the position. Find the move you should have played.
- `hint` — If you are stuck, press Hint. It shows which piece to move.
- `wrong-move` — Play the move you played in the game, and the card says it was the mistake, and what was best.
- `next-card` — Then the card grades itself, and the next one comes up.
- `solve` — Play the best move. The opponent answers, and you go on until the position is won.
- `back` — The back shows the game's moves, and the grade of each move.
- `stats` — Below the board, the stats from your other games show which moves you played at this position, and how those games ended.
