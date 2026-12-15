# Videos

Short screen recordings with a synthetic voice and captions. Each one is made from a storyboard in this folder, so the
text, the voice, the captions and the picture change together when a storyboard changes.

| Video | Storyboard |
|---|---|
| Solve a card | [solve-a-card.md](solve-a-card.md) |

## Making a video

You need Anki's test profile (see [card/e2e/README.md](../../card/e2e/README.md)), `ffmpeg` with libass, and a desktop
with a screen-cast portal (KDE, GNOME). The voice runs offline.

```sh
cd card
node e2e/video.mjs setup      # once: the Piper voice, in ~/.cache/knightly-review-video
node e2e/video.mjs solve-a-card
```

The first recording shows the desktop's picker: choose the whole screen. The choice is kept. Keep the test Anki on
that screen and uncovered while it records.

## Voice

The voice is `en_GB-alba-medium` for [Piper](https://github.com/OHF-Voice/piper1-gpl), trained on a speech dataset
from the University of Edinburgh (CC BY 4.0), read faster and with more variation than Piper's default. It is downloaded
at setup, not stored here. The quiet music is a CC0 recording of Bach's Prelude and Fugue No. 1 (see
[THIRD_PARTY_NOTICES](../../THIRD_PARTY_NOTICES.md)).
