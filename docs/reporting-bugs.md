# How to report a bug

Before opening a new issue, check [existing issues](https://github.com/Defiance4331/wozmod/issues)
to see if someone else already reported it, and make sure you are on the
[latest release](https://github.com/Defiance4331/wozmod/releases/latest).
If you want to keep a report, copy the `.txt` file somewhere else before updating or uninstalling.

## 1. Find the right report file

wozmod saves a small text report automatically every time you play, so you do not need to
reproduce a bug or turn on logging first.

- **If you could close the game normally**, just quit to desktop.
- **If the game crashed, froze, or had to be force-quit**, open it once more so wozmod can
  finish saving the report. The main menu is far enough.

Open your Musou Orochi Z folder, then open **wozmod → reports**. (Windows may hide the `.txt`
extension.)

| What happened | File to open |
| --- | --- |
| Something went wrong, and you quit normally | `latest.txt` |
| The game crashed | `last-crash.txt` |
| The game closed suddenly with no crash record (force quit, power loss, etc.) | `last-unconfirmed-exit.txt` |
| You played again after the bug happened | `history` (files are named by UTC start time) |

**Check the UTC start time near the top** to make sure you have the right run. `latest.txt` is
replaced each time you close the game, while `last-crash.txt` and `last-unconfirmed-exit.txt`
stay around after later normal runs.

The line below the start time tells you whether wozmod actually loaded and if anything went
wrong at startup. Older files in `history` keep the last eight runs, named like
`run-20261205-143010-125.txt` (5 December 2026, 14:30:10 UTC). If a session was very long,
earlier steps may be trimmed out, so a short note on what you were doing helps.

### If setup failed

- **Windows:** paste `%APPDATA%\wozmod` into File Explorer's address bar and open
  `setup-failure.txt`.
- **Linux:** open `~/.config/wozmod/setup-failure.txt` (or `$XDG_CONFIG_HOME/wozmod` if set).

That file holds the most recent install or uninstall failure on your computer.

### If there is no report file

Sometimes an early crash, an older version, or a read-only folder leaves no report behind.
You can still open an issue; just mention which file was missing along with your wozmod
version, OS, and any error message you saw.

## 2. Check it before posting

Nothing is uploaded automatically. Reports contain numbers and status codes (wozmod version,
hardware and display settings, controller type, scene, team IDs, timings, and errors) with no
saves, file paths, or game files.

Because GitHub issues are public, give the file and any screenshots a quick look before
attaching them. Please do not attach saves, game files, raw logs, or memory dumps.

If you would rather leave out hardware or gameplay details, open **wozmod-setup**, pick your
game folder, click **Report a problem**, uncheck **Hardware** or **Gameplay and teams**, and
save a copy. For an older file in `history`, edit a copy yourself before uploading.

## 3. Open an issue

Go to [new issues](https://github.com/Defiance4331/wozmod/issues/new/choose) and pick
**Bug report**. Stick to one bug per issue so we can track fixes cleanly.

Drag your `.txt` file into the **Bug report file** box and wait for the upload to finish.
A screenshot or short clip helps a lot for visual bugs.

### Example

> **Frame rate drops back to 60 after reopening display settings**
>
> A couple of minutes after launch, I changed Frame Rate from 60 to 120, applied it, went back
> to the main menu, and opened display settings again. It showed 60 instead of 120 both times
> I tried. Report file and screenshot attached.
