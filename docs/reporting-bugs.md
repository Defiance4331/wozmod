# How to report a bug

[Search existing issues](https://github.com/Defiance4331/wozmod/issues) first.
If someone has reported the same bug, add any new details there. Check the
[latest release](https://github.com/Defiance4331/wozmod/releases/latest).
**Copy the report you need before updating or uninstalling.**

## 1. Find the affected run

Reports are automatic. You can report a bug that happened only once.
For a problem in a menu, movie or battle, close the game normally.
After a crash, freeze or forced exit, start the game again once so wozmod
can recover the report. You can leave it at the menu while you look.

Open the game folder in File Explorer, then open **wozmod** → **reports**.
Windows may hide the `.txt` extension. On Linux, use your file manager
and open the same folders inside the game installation.

```text
📁 Game folder
└── 📁 wozmod
    └── 📁 reports
        ├── 📁 history
        │   └── 📄 run-20261205-143010-125.txt
        ├── 📄 HOW TO REPORT A BUG.txt
        ├── 📄 last-crash.txt
        ├── 📄 last-unconfirmed-exit.txt
        └── 📄 latest.txt
```

| What happened | File to review |
| --- | --- |
| Something went wrong but you could quit normally | `latest.txt` |
| wozmod recorded a crash or runtime termination | `last-crash.txt` |
| The game stopped without recording how it closed | `last-unconfirmed-exit.txt` |
| You played again since the problem | Check `history` for the matching start time |

**Check the UTC start time at the top.** The latest report covers the last
closed or recovered run. Closing the game again replaces it. The two special
files survive later normal exits and may refer to older incidents. An
unconfirmed exit can follow a forced quit or power loss. It doesn't prove
the game crashed. Files only appear when there is a matching report.

Read the startup message below the start time. “Game closed normally”
describes how the game ended. “wozmod started” confirms that the mod
loaded. A warning underneath tells you which feature had trouble. If
patching failed, include that message even if the game kept running.

The history folder keeps up to eight reports. For example,
`run-20261205-143010-125.txt` started on 5 December 2026 at 14:30:10.125 UTC.
Timeline times count from launch. The first 32 and most recent 96 transitions
are kept separately from the last 256 detailed events. A gap tells you some
events were omitted. Your description helps fill in what happened.

### If setup failed

You can report an installation or uninstall failure even if the game never
started. Paste `%APPDATA%\wozmod` into File Explorer's address bar and open
`setup-failure.txt`. On Linux, look in `~/.config/wozmod` or under
`$XDG_CONFIG_HOME/wozmod` if configured. This is the most recent recorded
setup failure on that computer. Check that the operation and reason match.

### If there is no report

An early failure, older build or folder without write access can leave no
report. You can still file an issue. Explain which file was missing and
include the version, operating system and visible error with personal
information removed.

## 2. Review the text

Nothing is sent automatically. The report can include your mod build,
system and graphics details, settings, controller type, scene, team IDs,
timings and error codes. Review it and any screenshots before sharing.
**GitHub issues are public. Keep raw logs, binary files, saves, memory
dumps and game files private.**

To leave out hardware or gameplay, open setup, select the game folder and
choose **Report a problem**. Pick the affected run, clear **Hardware** or
**Gameplay and teams**, review the preview and save a new file. Setup can
also export **Last setup failure**. The run selector uses separate local
records for the current run, previous normal exit, crash and unconfirmed
exit. For an older history file, edit a copy before sharing.

## 3. File one issue per bug

[Open a new issue](https://github.com/Defiance4331/wozmod/issues/new/choose)
and choose **Bug report**. Give it a title that describes the symptom.
Include what you did, what happened, what you expected, where it happened,
how often it happens and roughly how far into the session you were, if known.
A menu or location description is enough. You don't need a stage ID.

```mermaid
flowchart LR
    A["Open the text file"] --> B{"Right run?"}
    B -->|Yes| C["Review and redact a copy"]
    B -->|No| D["Check history"]
    D -->|Found| C
    C --> E["Attach the copy"]
    D -->|Missing| F["Explain what is missing"]
```

Drag the reviewed text file into **Reviewed text report**. Wait for the
upload to finish before submitting. A screenshot or short video helps
with visual bugs.

### Example

> **Display setting changes back after reopening the menu**
>
> About two minutes after launch, I changed the frame rate from 60 to 120,
> applied it, returned to the main menu and reopened display settings.
> I expected 120 to stay selected. It showed 60 again on both attempts.
> I attached the report from that run and a screenshot.
