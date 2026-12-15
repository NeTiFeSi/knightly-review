# Installation

This page installs the add-on and Stockfish. Cards are made on a computer; phones get them through Anki sync.

> **Related articles:** [Getting started](getting-started.md) · [Mobile](mobile.md) · [Troubleshooting](troubleshooting.md)

## Requirements

- [Anki](https://apps.ankiweb.net/) 25.07 or newer, on Windows, macOS or Linux. Older versions run Python 3.9, which the add-on no longer supports.
- [Stockfish](https://stockfishchess.org/). The add-on finds an installed one or downloads it for you (below).
- A Lichess or Chess.com account whose games you want to study.

## Installing the add-on

The easy way: in Anki, open **Tools → Add-ons → Get Add-ons…**, paste the code `208769069` (the [AnkiWeb page](https://ankiweb.net/shared/info/208769069)) and press OK.

Or download `knightly_review.ankiaddon` from the [latest release](https://github.com/NeTiFeSi/knightly-review/releases/latest) and double-click it, or use **Tools → Add-ons → Install from file…**.

Then restart Anki.

> [!NOTE]
> Anki loads an add-on's code only at startup, so an update needs a restart too.

A sample deck, `knightly-sample.apkg`, is on the release page if you want to see the cards before you install anything else.

## Installing Stockfish

After the restart, the settings window opens as a welcome window (see [Getting started](getting-started.md)). Check on its **Engine** page that Stockfish was found. If it isn't installed, the Stockfish window (**Change…**) offers two ways to get it:

| Your system | Install it yourself | Or let the add-on do it |
|---|---|---|
| Windows 10/11 | `winget install --id Stockfish.Stockfish -e` (the add-on can run it for you) | **Download Stockfish for me** |
| macOS | `brew install stockfish` if you use Homebrew (the add-on can run it for you) | **Download Stockfish for me** |
| Arch, Manjaro, EndeavourOS | `yay -S stockfish` or `paru -S stockfish` (it's in the [AUR](https://aur.archlinux.org/packages/stockfish), not the official repos; the add-on only shows this if `yay` or `paru` is installed) | **Download Stockfish for me** |
| Debian, Ubuntu, Mint | `sudo apt install stockfish` | **Download Stockfish for me** |
| Fedora | `sudo dnf install stockfish` | **Download Stockfish for me** |
| openSUSE | `sudo zypper install stockfish` | **Download Stockfish for me** |
| Anything else (NixOS, Void, Alpine, RHEL…) | your package manager, if it has Stockfish | **Download Stockfish for me** |

**Download Stockfish for me (official build, about 100 MB)** fetches the official build from the Stockfish GitHub releases, checks it, and keeps it inside the add-on's folder. No admin rights needed.

![The Stockfish window](img/stockfish.png)

## Updating

In **Tools → Add-ons**, press **Check for Updates**, or install the new `.ankiaddon` over the old one, and restart Anki. Your settings are kept.

## Uninstalling

Remove it in **Tools → Add-ons → Knightly Review → Delete**. The notes it made stay in your collection. Delete the **Knightly Review** deck and note type yourself if you don't want them.

## See also

- [Getting started](getting-started.md)
- [Troubleshooting](troubleshooting.md#stockfish-is-not-found)
