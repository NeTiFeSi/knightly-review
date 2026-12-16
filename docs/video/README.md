# Videos

Short screen recordings with a synthetic voice and captions. Each one is made from a storyboard in this folder, so the
text, the voice, the captions and the picture change together when a storyboard changes.

| Video | Storyboard |
|---|---|
| First cards | [first-cards.md](first-cards.md) |
| Solve a card | [solve-a-card.md](solve-a-card.md) |
| Settings | [settings.md](settings.md) |
| On the phone | [on-the-phone.md](on-the-phone.md) |

## Making a video

You need Anki's test profile (see [card/e2e/README.md](../../card/e2e/README.md)), `ffmpeg` with libass, and a desktop
with a screen-cast portal (KDE, GNOME). The voice runs offline.

```sh
cd card
node e2e/video.mjs setup      # once: the Piper voice, in ~/.cache/knightly-review-video
node e2e/video.mjs solve-a-card      # any storyboard above; --rejoin joins the last recording again
```

The phone video (`on-the-phone`) is recorded on the test phone with `adb screenrecord`; set `KR_DROID_USER`,
`KR_DROID_PACKAGE` and `KR_ADB_SERIAL` as for the [e2e runner](../../card/e2e/README.md), and keep the phone unlocked.

The first recording shows the desktop's picker: choose the whole screen. The choice is kept. Keep the test Anki on
that screen and uncovered while it records.

## Voice

The voice is `en_GB-alba-medium` for [Piper](https://github.com/OHF-Voice/piper1-gpl), trained on a speech dataset
from the University of Edinburgh (CC BY 4.0), read faster and with more variation than Piper's default. It is downloaded
at setup, not stored here. The music is "Chess Tactician" from Pixabay. The site refuses programs, so download it in a browser and save it as
`~/.cache/knightly-review-video/chess-tactician.mp3`; or pass another track with `--music FILE --gain X`. The licences
are in [THIRD_PARTY_NOTICES](../../THIRD_PARTY_NOTICES.md).

## The long video

`full-walkthrough.mp4` has music and no words: a new user's first run, for real. It starts with an empty Anki profile and
the add-on already installed, shows the Get Add-ons window with the add-on's code (and does not press OK), opens the
welcome window, types three accounts (Chess.com `gothamchess` and Lichess `Crew64` as the user's, Chess.com `hikaru`
as another player's), sets 12 threads and 4 GB of hash, saves, and lets the update run (that part sped up) until every
stage is idle. Only then does it hide the progress window and review one of the user's own puzzles: Anki starts a
review again when a card is added during it, so the review waits for the last card. The other player's guess cards are
put aside for that day (buried) so the first card is the user's own.

```sh
cd card
node e2e/video-full.mjs             # needs the network, Stockfish on PATH and the music file; about 4 minutes
```

It makes its own Anki folder (`~/.local/share/Anki2-knightly-e2e-video`, removed at the start of the next run). The
helper add-on does what a hand would do, because Wayland gives no way to move the pointer, so no cursor moves. The
recording is cropped to the left monitor, where Anki is maximized: keep nothing else private on it.

## Showing a video on GitHub

GitHub plays a video inline only from its own upload. After making a video, drag its MP4 into a comment on a pull
request, post the comment, and paste the `https://github.com/user-attachments/assets/…` link alone on a line in the page
(see [Settings](../settings.md)). The MP4 stays in this folder as the source, and the link to it is shown under the
player for readers outside GitHub.
