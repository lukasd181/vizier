# Setting up Vizier

Vizier is a Civ 6 coach that lives inside Claude. While you play a
single-player game, you can ask Claude things like *"what should I do this
turn?"*, *"where should my Campus go?"* or *"is anyone about to win?"*, and it
answers from your actual game. It never plays for you, and it only sees what
you can see (no peeking through fog).

Setup takes about 10 minutes.

**You need:**
- **Civilization VI on Steam** (tested with Gathering Storm)
- **Claude Desktop**: download it from [claude.ai/download](https://claude.ai/download) and sign in
- **Windows 10 or 11** (Mac and Linux: see [the end of this page](#mac-and-linux))

> **Heads-up:** Vizier reads the game through Firaxis's debug connection (the
> "tuner"). While the tuner is on, **Steam achievements are disabled**. You can
> turn it off again any time.

---

## Windows, step by step

### 1. Install the Civ VI SDK (free)

The tuner Vizier connects to comes with Firaxis's free modding SDK.

1. Open **Steam** and go to **Library**.
2. In the dropdown above your game list, tick **Tools**.
3. Find **Sid Meier's Civilization VI SDK** and click **Install**.

You don't need to open it. If you ever do, close **FireTuner** before playing
with Vizier: the game only allows one tuner connection at a time.

### 2. Download Vizier

1. Go to [github.com/lukasd181/the-chancellor](https://github.com/lukasd181/the-chancellor).
2. Click the green **Code** button → **Download ZIP**.
3. Right-click the downloaded file → **Extract All…** → **Extract**.
   (Don't run anything from inside the zip.)

### 3. Run the installer

Open the extracted folder and **double-click `Install-Vizier.bat`**.

If Windows shows *"Windows protected your PC"*, click **More info** → **Run
anyway**. Windows says this about any script downloaded from the internet.

The installer explains each step and **asks before changing anything**. Answer
`y` to the questions:

| Step | What happens |
|---|---|
| Python | Uses your Python 3.12+, or offers to install it for you (via winget, no admin needed) |
| Install | Puts Vizier in `%LOCALAPPDATA%\Vizier`, a private folder that touches nothing else |
| `vizier` command | Optionally lets you type `vizier` in any terminal |
| Game setup | Checks for the SDK, turns on the tuner setting if it finds it, and installs the optional in-game alert panel mod |
| Claude Desktop | Adds Vizier to Claude Desktop (your other settings are kept, and a backup is made first) |
| Check | Runs `vizier doctor` and shows what's ready and what's left |

It's normal for **"Game connection"** to fail at the end if Civ 6 isn't
running yet.

### 4. Turn on the tuner in Civ 6

1. Start Civ 6.
2. Go to **Options** → **Game** → set **Tuner (disables achievements)** to **On**.
3. **Restart Civ 6** (the setting only applies after a restart).

### 5. Restart Claude Desktop

Quit Claude Desktop completely: right-click its icon in the system tray
(bottom-right, near the clock) → **Quit**. Then open it again.

### 6. Play

1. In Civ 6, load or start a **single-player** game (the main menu doesn't count).
2. In Claude Desktop, start a new chat and ask away:
   - *"What should I do this turn?"*
   - *"Where should I settle next?"*
   - *"Where should my Theater and Entertainment Complex go? Pin them."*
   - *"Am I safe from Korea?"*
   - *"Why did I lose?"* (after a game)

   You'll also find ready-made prompts under **+** → **vizier** (turn-check,
   plan-victory, war-check, post-game-review).

**Optional: in-game alert panel.** In Civ 6, go to **Additional Content** →
**Mods** and enable **Vizier Alerts** before loading a game. It shows Vizier's
top 3 alerts on screen each turn.

---

## Check your setup any time

Open a new terminal (Windows Terminal or PowerShell) and run:

```
vizier doctor
```

It only reads, never changes anything, and tells you what to fix. Example:

```
✓ Python             3.12
✓ Civ VI SDK         D:\SteamLibrary\steamapps\common\Sid Meier's Civilization VI SDK
✓ Tuner              EnableTuner 1 in ...\AppOptions.txt
✓ In-game panel mod  installed
✓ Game connection    connected; game loaded (CIVILIZATION_PERSIA, seed 12345)
✓ Claude Desktop     registered
```

(If you skipped the PATH step, use `%LOCALAPPDATA%\Vizier\vizier.cmd doctor`.)

---

## Troubleshooting (Windows)

| Problem | Fix |
|---|---|
| *"Python 3.12+ not found"* or the Microsoft Store opens | Let the installer install Python, or install it from [python.org](https://www.python.org/downloads/windows/) and tick **Add python.exe to PATH**. Then run the installer again |
| *"Running scripts is disabled on this system"* | Start the installer with `Install-Vizier.bat`, not the `.ps1` file. The `.bat` handles this |
| Doctor says **Civ VI SDK** is missing | Do [step 1](#1-install-the-civ-vi-sdk-free). If your Steam games are on another drive, Vizier finds them through Steam's library list. To point it somewhere else, set `VIZIER_SDK_DIR` |
| *"Can't reach the game"* | Civ 6 must be running **with a game loaded**, and the tuner on (step 4, then restart Civ) |
| It connects, then hangs or times out | Close **FireTuner** (and any other tool using the tuner), then **restart Civ 6**. The tuner can lock up after a failed connection |
| Vizier doesn't show up in Claude Desktop | Quit Claude Desktop **from the tray icon** (closing the window isn't enough) and reopen it. Check **Settings → Developer**: `vizier` should be listed |
| You use WSL | Run the installer from Windows itself. Connections from WSL to the game are unreliable |
| Your Documents folder is on OneDrive | Nothing to do: Vizier finds your real Documents folder |
| Advice looks odd for a modded game | Vizier reads the rules from the running game, so mods are respected. Run `vizier doctor` and open an issue with its output |

## Updating

Download the newest ZIP and double-click `Install-Vizier.bat` again. Your
goals and game history are kept.

## Uninstalling

1. Delete the folder `%LOCALAPPDATA%\Vizier`.
2. Delete your Vizier data: `%USERPROFILE%\.vizier`.
3. In Claude Desktop's config (`%APPDATA%\Claude\claude_desktop_config.json`),
   remove the `"vizier"` entry, or restore `claude_desktop_config.json.vizier-backup`.
4. In Civ 6: **Options → Game → Tuner** → **Off** (achievements come back).
   Delete `Documents\My Games\Sid Meier's Civilization VI\Mods\VizierAlerts`.
5. If you added the `vizier` command: Windows Settings → search "environment
   variables" → **Edit environment variables for your account** → **Path** →
   remove the `...\AppData\Local\Vizier` line.

## Privacy

Vizier runs entirely on your PC and talks to Civ 6 over your own machine
(`127.0.0.1`). It has no telemetry and sends nothing anywhere. Claude only sees
the text answers to the questions you ask, already filtered by fog of war.
More in the [README](README.md#privacy).

---

## Mac and Linux

You'll need Python 3.12+ and Claude Desktop or Claude Code.

```bash
git clone https://github.com/lukasd181/the-chancellor.git
cd the-chancellor
python3.12 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/vizier setup --claude-desktop   # asks before each change
.venv/bin/vizier doctor
```

On Mac and Linux, `vizier setup` turns the tuner on for you (there's no menu
option). Restart Civ 6, load a single-player game, and restart Claude Desktop.
See the [README](README.md#quick-start) for Claude Code and more details.
