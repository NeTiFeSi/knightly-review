# Mobile

Cards are made on the computer only. They reach AnkiDroid, AnkiMobile and AnkiWeb through normal Anki sync.

> **Related articles:** [Installation](installation.md) · [Reviewing cards](reviewing-cards.md) · [Settings](settings.md#card-settings)

https://github.com/user-attachments/assets/a91ef40d-dcea-4ace-8a7a-480dda655042

*A card on AnkiDroid (23 s, with sound). [MP4 file](video/on-the-phone.mp4).*

![The card on a phone, night mode](img/phone.png)

## Support

| App | Status |
|---|---|
| AnkiDroid | Tested on 2.25. Both of its study screens work, and the play-out engines run in its card. |
| AnkiMobile (iOS) | Gets the cards through sync; not tested by the author. The play-out engines (WebAssembly) have not been tried there. |
| AnkiWeb | Gets the cards through sync; not tested by the author. |

## Settings on the phone

⚙ on a card changes that device only, unless you press **Save for all devices**. Then every device that syncs gets the setting.

## What works on the phone

- Reviewing, hints and grading work as on the desktop.
- Moves that review notes judge themselves are judged on the phone by the card's engine. A search takes a few times longer than on a computer; when a play-out is about to fail, the card looks again with a longer search, which can take around 10 seconds.
- A line judged on AnkiDroid is not saved in the note (only Anki desktop writes it), but lines saved on the desktop sync to the phone.
- The 🚫 button (dismiss a puzzle) is on Anki desktop only.

## See also

- [Troubleshooting](troubleshooting.md)
