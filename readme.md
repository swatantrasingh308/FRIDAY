# F.R.I.D.A.Y. — Personal AI Assistant

A futuristic, Indian Spider-Man-themed Windows 11 desktop AI assistant built with **Python**, **PyQt6**, **Google Gemini Live**, **local offline voice wake (Vosk)**, **Adaptive Reinforcement Learning**, and **Windows 11 Desktop Skills**.

Developed and owned by **DIMISI TECHNOLOGIES PVT LTD**.

Repository: `https://github.com/shikhar040/Master.git`

---

## Table of Contents

1. [What's Included](#whats-included)
2. [Prerequisites](#prerequisites)
3. [Quick Start — Windows 11 (Source Mode)](#quick-start--windows-11-source-mode)
4. [macOS & Linux Setup](#macos--linux-setup)
5. [First Launch & Gemini API Key](#first-launch--gemini-api-key)
6. [Custom Voice Wake & Desktop App Setup](#custom-voice-wake--desktop-app-setup)
7. [Adaptive Intelligence & Windows 11 Skills](#adaptive-intelligence--windows-11-skills)
8. [Build Standalone Windows Executable (`FRIDAY.exe`)](#build-standalone-windows-executable-fridayexe)
9. [Create the Desktop Shortcut & Compile the Installer](#create-the-desktop-shortcut--compile-the-installer)
10. [Run Automated Tests](#run-automated-tests)
11. [CLI Launch Flags & Keyboard Shortcuts](#cli-launch-flags--keyboard-shortcuts)
12. [Troubleshooting](#troubleshooting)
13. [Privacy & Security Notes](#privacy--security-notes)
14. [Detailed Setup Prompt (Copy-Paste for AI Assistants)](#detailed-setup-prompt-copy-paste-for-ai-assistants)

---

## What's Included

- **Indian Spider-Man Holographic HUD (`ui.py`, `ui_theme.py`, `ui_widgets.py`, `core/avatar.py`):**
  3-column desktop command center featuring a live 3D-tracked cyan low-poly AI avatar in a crimson zari-embroidered hood, rotating HUD rings, golden chest spider emblem, DIMISI chrome branding, metallic crimson spider desktop icon, live system monitoring, file upload zone, color-coded activity log, and reactive audio waveform.
- **Custom Local Voice Wake & Windows Lifecycle (`core/custom_wake.py`, `core/desktop_lifecycle.py`, `ui_wake_settings.py`):**
  - User-defined wake phrase (e.g., `Hey Alfred`, `Suno F.R.I.D.A.Y.`, `Wake up F.R.I.D.A.Y.`, or Hindi phrases) with an explicit **ON/OFF toggle** to open the app by voice command.
  - Offline Apache-2.0 **Vosk** dynamic-grammar recognizer with `[unk]` rejection, single-breath command segmentation (`"Hey Alfred, open VS Code"` → dispatches `"open VS Code"` once), RAM-only ring buffer, non-blocking worker queue, cooldown, deduplication, speaking/echo gate, authoritative `F4` mute, and 3-attempt RAM-only test mode.
  - Single-instance local IPC guard, system tray icon & menu, optional per-user Windows sign-in startup (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` with `--background`), and Known Folders Desktop shortcut creation/repair (`--fullscreen`).
- **Adaptive Intelligence & Reinforcement Learning (`intelligence/`, `storage/`, `ui_intelligence.py`):**
  Multi-layer SQLite memory (short-term, long-term, hybrid semantic vector search, episodic), error correction pipeline, reward engine, LinUCB contextual bandit policy, adaptive prompt builder, privacy mode, feedback bar, and Intelligence Dashboard.
- **Windows 11 Desktop Skills & Workflows (`windows_skills/`, `actions/windows_skills.py`, `ui_windows_skills.py`):**
  Multi-source installed app discovery, safe UI Automation window/dialog control, teach-by-demonstration workflow recording/replay, VS Code / Android Studio / Flutter / Git / WSL environment diagnostics, project-local config fixes, and reversible Windows settings management.
- **Packaging (`FRIDAY.spec`, `installer/FridayInstaller.iss`):**
  Windowed (`--noconsole`) PyInstaller one-dir executable build (`dist\FRIDAY\FRIDAY.exe`) and Inno Setup 6 per-user installer script.

---

## Prerequisites

- **Operating System:** Windows 11 (recommended, 64-bit) — macOS & Linux are also supported for core source mode.
- **Python:** **3.11, 3.12, or 3.13** (`3.11` / `3.12` recommended). Enable **Add Python to PATH** during installation.
- **Git:** Latest version from [git-scm.com](https://git-scm.com/).
- **Hardware:** Working microphone & speakers/headphones for voice interaction.
- **Gemini API Key:** Generate one in [Google AI Studio](https://aistudio.google.com/apikey).
- **Optional (Windows packaging):** [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`ISCC.exe`) if you want to compile `installer\FridayInstaller.iss` into `FRIDAY-Setup-2.0.0.exe`.

---

## Quick Start — Windows 11 (Source Mode)

Open **PowerShell** and run:

```powershell
# 1. Clone the repository
git clone https://github.com/shikhar040/Master.git
cd Master

# 2. Create and activate a virtual environment
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Upgrade pip and install core dependencies + Playwright browsers
python -m pip install --upgrade pip
python setup.py

# 4. Install optional packages for Custom Voice Wake & Windows EXE packaging
python -m pip install vosk pyinstaller

# 5. Launch F.R.I.D.A.Y.
python main.py
```

### If PowerShell blocks `Activate.ps1`
You do **not** need to change your execution policy. Call `.venv\Scripts\python.exe` directly:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe setup.py
.\.venv\Scripts\python.exe -m pip install vosk pyinstaller
.\.venv\Scripts\python.exe main.py
```

### What `python setup.py` does
- Installs all OS-appropriate packages from `requirements.txt`.
- Downloads Playwright's Chromium and Firefox browsers for browser automation.
- If Playwright download fails, F.R.I.D.A.Y. still runs; retry later with:
  ```powershell
  .\.venv\Scripts\python.exe -m playwright install chromium firefox
  ```

---

## macOS & Linux Setup

```bash
git clone https://github.com/shikhar040/Master.git
cd Master
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python setup.py
python -m pip install vosk    # optional: local custom voice wake
python main.py
```

Native Linux utilities (install as needed via your package manager): `pulseaudio-utils` (`pactl`), `brightnessctl`, `xdg-utils`, `wmctrl` / `xdotool`.

---

## First Launch & Gemini API Key

On first launch, F.R.I.D.A.Y. shows its initialization screen:

1. Paste your **Gemini API key**.
2. Confirm the detected operating system.
3. Click **INITIALISE SYSTEMS**.

The key is stored locally in `config/api_keys.json` (excluded from Git via `.gitignore`). Never commit or share `config/api_keys.json`. No `.env` file is required.

---

## Custom Voice Wake & Desktop App Setup

1. Launch F.R.I.D.A.Y. and click the **⚙** settings drawer icon.
2. Select **🎙 LAUNCH & VOICE WAKE**.
3. Toggle **Enable Voice Wake — Open app by custom voice command (local mic only)** **ON**.
4. Enter your **Custom Wake-Up Phrase** (does **not** rename the assistant or reset memory/profile):
   - Examples: `Hey Alfred`, `Wake up F.R.I.D.A.Y.`, `Suno F.R.I.D.A.Y.`, or `अल्फ्रेड सुनो` (select `hi-IN` for Hindi).
   - Optionally add comma-separated **Alternative Phrases**.
5. Choose your **Language / Model** (`en-US`, `en-IN`, or `hi-IN`) and **Microphone**. Confirm movement on the **LIVE MIC LEVEL** meter.
6. Click **DOWNLOAD MODEL** to fetch the Apache-2.0 small Vosk model locally:
   - In source mode: saved under `config/wake_models/`.
   - In packaged `.exe` mode: saved under `%LOCALAPPDATA%\DIMISI\FRIDAY\wake_models\`.
7. Click **TEST PHRASE (3×)** to verify recognition in RAM only (never executes commands).
8. Configure optional Windows launch & tray preferences:
   - **Desktop launch in full screen (`--fullscreen`)**
   - **Start at Windows sign-in** (per-user `HKCU\...\Run` entry, independent of microphone access)
   - **Start quietly in system tray at sign-in (`--background`)**
   - **Keep running in tray when I close the window (`X` hides instead of quitting)**
   - **Return to tray after background voice request finishes** / **Keep assistant open after wake**
9. Click **SAVE & ENABLE**.

> Standby audio is kept strictly in a bounded RAM ring buffer and is never recorded to disk or uploaded to any cloud service. Muting (`F4`), pausing from the tray, or closing immediately clears the buffer.

---

## Adaptive Intelligence & Windows 11 Skills

- **Intelligence Dashboard:** Open via **⚙ → INTELLIGENCE** to inspect saved memories, learned preferences, corrections applied, LinUCB policy version, verified task success rate, toggle learning / long-term memory / Private Mode, export data, or reset policies.
- **Response Feedback Controls:** Use the feedback bar (`👍`, `👎`, `Correct`, `Remember`, `Forget`, `Regenerate`) beneath assistant responses to train adaptive preferences.
- **Windows 11 Skills:** Open via **⚙ → WINDOWS SKILLS** to inspect discovered apps, teach/replay UI workflows, check dev stack diagnostics (VS Code, Android Studio, Flutter, Java/JDK, Python, Git, WSL), and manage reversible Windows settings. Destructive/sensitive actions (install, uninstall, delete, send external messages, test runs) require explicit on-screen confirmation.

---

## Build Standalone Windows Executable (`FRIDAY.exe`)

From the project root in PowerShell (make sure **no running `FRIDAY.exe`** is open before rebuilding so PyInstaller can replace `dist\FRIDAY\` cleanly):

```powershell
# 1. Stop any running packaged F.R.I.D.A.Y. instance first if rebuilding
Get-Process -Name "F.R.I.D.A.Y." -ErrorAction SilentlyContinue | Stop-Process -Force

# 2. Ensure PyInstaller and Vosk are installed in .venv
.\.venv\Scripts\python.exe -m pip install vosk pyinstaller

# 3. Build dist\FRIDAY\FRIDAY.exe (windowed, no console, embedded config\friday.ico)
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean FRIDAY.spec

# 4. Mirror runtime assets beside FRIDAY.exe (excludes api_keys.json & local DBs!)
$dist = ".\dist\FRIDAY"
New-Item -ItemType Directory -Force -Path "$dist\config", "$dist\core", "$dist\dashboard" | Out-Null
Copy-Item ".\config\friday.ico"       "$dist\config\friday.ico" -Force
Copy-Item ".\assets"                 "$dist\assets" -Recurse -Force
Copy-Item ".\core\face_model.obj"    "$dist\core\face_model.obj" -Force
Copy-Item ".\core\prompt.txt"        "$dist\core\prompt.txt" -Force
Copy-Item ".\actions"                "$dist\actions" -Recurse -Force
Copy-Item ".\plugins"                "$dist\plugins" -Recurse -Force
Copy-Item ".\dashboard\static"       "$dist\dashboard\static" -Recurse -Force
```

> **Note:** Never copy `config/api_keys.json`, `storage/*.db*`, or `memory/long_term.json` into `dist\FRIDAY\` if sharing or distributing the build.

---

## Create the Desktop Shortcut & Compile the Installer

### 1. Create / Repair Desktop Shortcut (`FRIDAY.lnk`)
Uses the Windows Known Folders API (works with OneDrive-redirected desktops, spaces, and Unicode paths):

```powershell
$dist = (Resolve-Path ".\dist\FRIDAY").Path
.\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'.'); from core.desktop_lifecycle import create_or_repair_desktop_shortcut; print(create_or_repair_desktop_shortcut(assistant_name='F.R.I.D.A.Y.', icon_path=r'$dist\config\friday.ico', target_override=(r'$dist\FRIDAY.exe', '--fullscreen', r'$dist')))"
```

You can also click **REPAIR DESKTOP SHORTCUT** anytime inside **⚙ → LAUNCH & VOICE WAKE**.

To flush the Windows Explorer icon cache after updating `config/friday.ico`:

```powershell
.\.venv\Scripts\python.exe -c "import ctypes; ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)"
ie4uinit.exe -show
```

### 2. Compile the Windows Installer (`installer\FridayInstaller.iss`)
Install **Inno Setup 6**, then run:

```powershell
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" "installer\FridayInstaller.iss"
```

Output: `installer\output\FRIDAY-Setup-2.0.0.exe` (per-user install to `%LOCALAPPDATA%\Programs\DIMISI\FRIDAY`, default-checked Desktop shortcut `--fullscreen`, Start Menu entries, optional `--background` sign-in startup unchecked by default, and clean uninstall).

---

## Run Automated Tests

Run all unit & integration tests from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
```

Test suites:
- `tests/test_launch_wake.py` — launch flags, phrase validation, single-breath command segmentation, atomic swap, dedup/cooldown, mute/speaking gates, test mode, config round-trip, temp `.lnk` shortcut creation.
- `tests/test_intelligence.py` — persistent memory, error correction, context tracking, LinUCB reward learning, override priority, memory deletion, private mode, permission boundaries.
- `tests/test_windows_skills.py` — app discovery, Unicode paths, teach/replay workflow, focus-loss safety, VS Code interpreter fix, safe PATH manager, Android/JDK isolation, WSL mapping, reversible settings, cancellation, private mode.
- `tests/test_requested_features.py` — architecture validator, custom voice workflows, safe archive extraction, design-file inspection, local BM25 NLP.

Run a live read-only Windows 11 environment probe:

```powershell
.\.venv\Scripts\python.exe tests\windows_integration_check.py
```

---

## CLI Launch Flags & Keyboard Shortcuts

### Launch Flags (`main.py` or `FRIDAY.exe`)
| Flag | Behavior |
|---|---|
| `--fullscreen` | Launch directly in full screen (also used by the Desktop shortcut). Explicit activation beats `--background`. |
| `--background` | Start quietly in the Windows system tray (used for sign-in startup). |
| `--settings` | Launch and open **Launch & Voice Wake** settings directly. |

Launching a second instance automatically signals the running primary instance via user-scoped local socket IPC and exits cleanly (`ExitCode 0`).

### Keyboard Shortcuts & Tray Menu
- **`F4`** — Authoritative microphone mute / unmute (stops capture & clears wake RAM buffer).
- **`F11`** — Toggle fullscreen.
- **`ESC`** — Interrupt current response / action.
- **System Tray (right-click):** `Open Full Screen`, `Pause / Resume Voice Wake`, `Mute Microphone [F4]`, `Settings — Launch & Voice Wake`, `Quit Completely`.

---

## Troubleshooting

- **Wrong Python version:** Check `.\.venv\Scripts\python.exe --version` (must be `3.11`–`3.13`).
- **Missing package / DLL:** Re-run `.\.venv\Scripts\python.exe setup.py` and `pip install vosk pyinstaller`.
- **Voice wake says `Model required` / `NOT DOWNLOADED`:** Open **⚙ → LAUNCH & VOICE WAKE**, pick your language (`en-US`, `en-IN`, or `hi-IN`), and click **DOWNLOAD MODEL**.
- **No microphone level:** Check Windows **Settings → Privacy & security → Microphone** (or click **MICROPHONE PRIVACY** inside **Launch & Voice Wake**), verify the right mic is selected, and ensure `F4` mute is off.
- **Desktop icon still shows the old icon:** Rebuild `FRIDAY.exe` after closing any running instance, run the `SHChangeNotify` + `ie4uinit.exe -show` commands above, or press `F5` on the Desktop.
- **PyInstaller fails with `PermissionError: Access is denied: dist\FRIDAY\FRIDAY.exe`:** Close F.R.I.D.A.Y. completely via **Tray → Quit Completely** before rebuilding.
- **Browser automation unavailable:** Run `.\.venv\Scripts\python.exe -m playwright install chromium firefox`.
- **Gemini authentication error:** Check internet connectivity, verify your API key in Google AI Studio, and re-enter it in F.R.I.D.A.Y..
- **Ignore `pynvml` `FutureWarning`:** Upstream deprecation notice from `pynvml`; safe to ignore unless switching to `nvidia-ml-py`.

---

## Privacy & Security Notes

The repository `.gitignore` intentionally excludes:
- `config/api_keys.json` (Gemini API key & local preferences)
- `config/certs/`, `config/whatsapp_web/`, `**/token*.json`, `**/client_secret*.json`, `.env*`
- `config/custom_voice_workflows.json`
- `config/wake_models/` (downloaded offline Vosk models)
- `memory/long_term.json`, `memory/*.db`, `storage/*.db*`
- `build/`, `dist/`, `installer/output/`, `.venv/`

Never commit API keys, OAuth tokens, TLS keys, or personal memory databases.

---

## Detailed Setup Prompt (Copy-Paste for AI Assistants)

Copy and paste the prompt below into an AI coding assistant (or follow it step by step yourself) to set up, verify, package, and launch **F.R.I.D.A.Y.** cleanly on a fresh Windows 11 PC:

```text
Set up and verify the complete F.R.I.D.A.Y. Personal AI Assistant desktop application
(developed by DIMISI TECHNOLOGIES PVT LTD) on this Windows 11 machine from:
https://github.com/shikhar040/Master.git

Follow these exact steps using Windows PowerShell syntax (use `;` and check
$LASTEXITCODE — do NOT use `&&` or `||` or assume POSIX utilities):

1. PREREQUISITE CHECK
   - Verify Git and Python 3.11, 3.12, or 3.13 are installed (`git --version`,
     `py -0`). Report if missing.
   - Check whether Inno Setup 6 (`ISCC.exe`) is installed (optional for
     compiling the installer later).

2. CLONE & VIRTUAL ENVIRONMENT
   - Clone `https://github.com/shikhar040/Master.git` into the chosen project
     directory and `cd Master` (if already cloned, check `git status` and pull
     safely without discarding user edits).
   - Create `.venv` with Python 3.11–3.13 (`py -3.11 -m venv .venv`).
   - Do NOT require changing PowerShell ExecutionPolicy; invoke
     `.\.venv\Scripts\python.exe` directly.
   - Upgrade pip, run `.\.venv\Scripts\python.exe setup.py`, and install
     optional voice-wake & packaging packages:
     `.\.venv\Scripts\python.exe -m pip install vosk pyinstaller`.
   - If Playwright browser downloads fail, log the error clearly and continue.

3. SYNTAX & AUTOMATED VERIFICATION
   - Compile-check key entrypoints: `main.py`, `ui.py`, `ui_theme.py`,
     `ui_widgets.py`, `ui_intelligence.py`, `ui_windows_skills.py`,
     `ui_wake_settings.py`, `core/custom_wake.py`, `core/desktop_lifecycle.py`.
   - Run the complete automated test suite from the repo root:
     `.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v`
   - Run the read-only Windows 11 integration probe:
     `.\.venv\Scripts\python.exe tests\windows_integration_check.py`
   - Confirm all unit tests pass. Do NOT modify the user's global PATH,
     installed projects, or Windows security settings during verification.

4. SECURITY & GIT HYGIENE CHECK
   - Confirm `.gitignore` excludes `config/api_keys.json`, `storage/*.db*`,
     `config/wake_models/`, `memory/long_term.json`, `build/`, `dist/`,
     `installer/output/`, and `.venv/`.
   - Never ask the user to paste secrets into source files or commit them.

5. PACKAGE WINDOWS EXECUTABLE (`dist\FRIDAY\FRIDAY.exe`)
   - Ensure no running `FRIDAY.exe` is locking `dist\FRIDAY\`.
   - Run: `.\.venv\Scripts\pyinstaller.exe --noconfirm --clean FRIDAY.spec`.
   - Mirror runtime asset folders (WITHOUT `api_keys.json`, `storage/*.db*`, or
     `memory/long_term.json`) directly alongside `dist\FRIDAY\FRIDAY.exe`:
     `config\friday.ico`, `assets\`, `core\face_model.obj`, `core\prompt.txt`,
     `actions\`, `plugins\`, `dashboard\static\`.

6. DESKTOP SHORTCUT & ICON CACHE
   - Call `core.desktop_lifecycle.create_or_repair_desktop_shortcut` pointing
     to `dist\FRIDAY\FRIDAY.exe` with `--fullscreen` and `dist\FRIDAY\config\friday.ico`
     (uses Windows Known Folders API so OneDrive-redirected desktops work).
   - Flush Windows Shell icon cache with `SHChangeNotify(0x08000000, 0, None, None)`
     and `ie4uinit.exe -show`.

7. INSTALLER (OPTIONAL)
   - If Inno Setup 6 (`ISCC.exe`) is installed, compile
     `installer\FridayInstaller.iss` to produce `installer\output\FRIDAY-Setup-2.0.0.exe`.
   - Otherwise, report that `installer\FridayInstaller.iss` is ready and provide
     the exact `ISCC.exe` command.

8. SMOKE TEST & CLEANUP
   - Launch `dist\FRIDAY\FRIDAY.exe --background` briefly, verify it stays alive
     with no console window, launch a second `dist\FRIDAY\FRIDAY.exe --fullscreen`
     to verify single-instance IPC forwarding exits cleanly with code 0, then
     terminate the test process cleanly.

9. FINAL REPORT & FIRST-USE GUIDE
   - Summarize: Python/package versions, test pass count, `FRIDAY.exe` path &
     size, Desktop `.lnk` path, installer status, any honest limitations (e.g.,
     local Vosk model not downloaded until user clicks DOWNLOAD MODEL in
     Settings → Launch & Voice Wake, sign-in startup not tested via logout,
     physical mic wake not yet tested).
   - Instruct the user on first launch: double-click the Desktop **F.R.I.D.A.Y.**
     icon → enter Gemini API key → open ⚙ → **LAUNCH & VOICE WAKE** → toggle
     ON → type custom wake phrase (e.g. "Hey Alfred" or "Suno F.R.I.D.A.Y.") → click
     **DOWNLOAD MODEL** → test with **TEST PHRASE (3×)** → click **SAVE & ENABLE**.
```
