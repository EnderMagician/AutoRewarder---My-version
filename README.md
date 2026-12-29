<div align="center">

<img src="assets/icon.png" width="96" alt="MinecrosoftRewards icon: a baby void dragon">

# MinecrosoftRewards

**Microsoft Rewards on autopilot, for one account or a whole island of them.**

![Stars](https://img.shields.io/github/stars/EnderMagician/MinecrosoftRewards?style=for-the-badge&label=STARS&color=e3b341)
![Downloads](https://img.shields.io/github/downloads/EnderMagician/MinecrosoftRewards/total?style=for-the-badge&label=DOWNLOADS&color=3FB950)
![Release](https://img.shields.io/github/v/release/EnderMagician/MinecrosoftRewards?style=for-the-badge&label=RELEASE&color=a970ff)

[**Download**](https://github.com/EnderMagician/MinecrosoftRewards/releases/latest) · [**User guide**](USER_GUIDE.md) · [What's new](#whats-new-in-46) · [Screenshots](#screenshots) · [Development](#development)

<img src="assets/screenshots/v4.8/batch_run.webp" width="520" alt="A Run all batch in the main window: a pillar fills as Sam's searches finish, then the dragon moves on to Robin">

</div>

MinecrosoftRewards is a desktop app that does the daily Microsoft Rewards routine in Microsoft Edge: Bing searches for PC and mobile, the Daily Set, More Activities and Visual Search. Start it by hand, run all your accounts in one go, or give each account its own schedule.

On the main window every account is a pillar: click its crystal to switch accounts, watch it fill up while running (a healing beam links the crystal to the baby void dragon), and click the dragon or visiting Endermen to play with them.

> [!IMPORTANT]
> Automating a third-party service may break its terms of service, and your account could be restricted. You use MinecrosoftRewards at your own risk. See the [disclaimer](#disclaimer).

## Contents

- [What's new in 4.6](#whats-new-in-46)
- [Install](#install)
- [Quick start](#quick-start)
- [Features](#features)
- [Screenshots](#screenshots)
- [Command line](#command-line)
- [Where your data is stored](#where-your-data-is-stored)
- [Development](#development)
- [Roadmap](#roadmap)
- [Help, credits and support](#help-credits-and-support)
- [Disclaimer](#disclaimer)

---

## What's new in 4.6

**A new look: the Outer Islands.** Every window was redrawn as a pixel-art scene inspired by Minecraft's End, with floating islands, chorus plants, Eye of Ender switches and an animated baby void dragon.

**Runs that finish the job**

| When this happens | MinecrosoftRewards now does this |
| :--- | :--- |
| One account fails during **Run all** | Goes on with the other accounts, then retries the missing work once at the end |
| Edge dies in the middle of the searches | Opens a new browser and continues with the remaining ones |
| The internet drops | Waits up to five minutes, and resends a search that never reached Bing |
| Your Windows PC is idle during a run | Keeps it from falling asleep (the screen may still turn off) |
| You start the app while it is already open | Shows the running window, also from the tray, instead of opening a second one |

**Safer data.** Damaged settings files are backed up before they are replaced, quitting during First Setup cleans up after itself, and search history is kept for 90 days.

> [!TIP]
> **Updating from an older version?** Close it completely first (tray icon → **Exit**). Your accounts and settings are kept. If you ever saved a Gemini API key, consider replacing it: older versions could write it to log files.

Full list: [release notes](https://github.com/EnderMagician/MinecrosoftRewards/releases/tag/v4.6.0).

---

## Install

| Platform | How |
| :--- | :--- |
| **Windows 10 or later** | Download `MinecrosoftRewards-Setup-<version>.exe` from the [latest release](https://github.com/EnderMagician/MinecrosoftRewards/releases/latest) and run it. Python is not needed. |
| **Linux** | [Run from source](#run-from-source). |

**You also need** Microsoft Edge, and on Windows .NET Framework 4.8 or higher (the installer checks for it). The app takes about 100 MB of disk space on Windows, and at least 1 GB of RAM is recommended.

<details>
<summary><b>Looking for a portable or ready-made Linux version?</b></summary>

<br>

This fork publishes the Windows installer only. The [original project](https://github.com/safarsin/AutoRewarder/releases/latest) offers `AutoRewarder-windows.zip` and `AutoRewarder-linux.tar.gz`, but **those don't include this fork's changes**.

To get a portable version of this fork, [build it yourself](#build). Put a folder named `config` next to the executable and all data stays inside it.

</details>

---

## Quick start

1. **Add an account.** Open **Your accounts** (the people icon) and choose **Add account**.
2. **Finish First Setup.** Edge opens with a separate profile for this account. Sign in to Microsoft there once.
3. **Choose the counts.** Set the PC and Mobile searches on the main window.
4. **Start.** **Start run** runs the selected account. **Run all** runs every account that is ready, using its saved schedule counts.

To run without clicking anything, set a time for each account in **Settings → Schedules** and open the eye at **Settings → General → Background auto-run**.

Closing the window sends the app to the tray. To quit, choose **Exit** from the tray icon.

The [user guide](USER_GUIDE.md) explains every step and setting.

---

## Features

### Searches

- PC searches (0–130) and mobile searches (0–99) per run, with mobile emulation for the mobile ones.
- **Search interests:** each account searches like one person with a few hobbies. There are [10 profiles](USER_GUIDE.md#search-interests), or you can choose a random mix.
- Over 10,000 built-in search terms, or terms [written by AI](USER_GUIDE.md#ai-generated-search-terms-llm) in your language with your own key (OpenAI, Anthropic, Gemini or any OpenAI-compatible service).
- Typing with pauses and corrected typos, curved mouse movement, smooth scrolling and coffee breaks.

### Daily tasks

- Daily Set, More Activities, points claiming and Visual Search, on both the old and the new Rewards dashboard.
- Turn each kind of task on or off, run the Daily Set first, or do **Daily tasks only** and skip the searches.

### Many accounts

- A separate Edge profile, schedule, history and statistics for each account.
- **Run all** with [adjustable pacing](USER_GUIDE.md#run-all-accounts-pacing): pauses between accounts, shuffled order, a few extra searches and an estimate of the time left.
- Accounts that are done for today are skipped. An account that still needs attention gets an amber crystal.

### Schedules and background runs

- A daily start time per account, at once or spread over several hours.
- Accounts scheduled for the same time wait for each other.
- Browser hidden or visible, close to tray, and a [command line](#command-line) for scripts.

### See what happened

- Live activity log with a countdown for longer pauses.
- Points balance read from your account, points per day, and totals for all accounts.
- Run history that gives the reason when a run fails, and a viewer for background logs.

---

## Screenshots

<sub>The accounts and numbers in these pictures are made up.</sub>

| Main window | Accounts |
| :---: | :---: |
| <img src="assets/screenshots/v4.8/main_idle.png" width="400" alt="Main window with five account pillars on a floating island"> | <img src="assets/screenshots/v4.8/accounts.png" width="400" alt="Accounts overlay, one floating island per account"> |

| Statistics | Run history |
| :---: | :---: |
| <img src="assets/screenshots/v4.8/statistics.png" width="400" alt="Statistics window with balance, lifetime activity and points per day"> | <img src="assets/screenshots/v4.8/history.png" width="400" alt="Run history with completed runs and one that needs attention"> |

<details>
<summary><b>Settings and background logs</b></summary>

<br>

| General | Daily tasks |
| :---: | :---: |
| <img src="assets/screenshots/v4.8/settings_general.png" width="400" alt="General settings"> | <img src="assets/screenshots/v4.8/settings_daily_tasks.png" width="400" alt="Daily tasks settings"> |

| Run all | Search terms |
| :---: | :---: |
| <img src="assets/screenshots/v4.8/settings_run_all.png" width="400" alt="Run all pacing settings"> | <img src="assets/screenshots/v4.8/settings_search_terms.png" width="400" alt="AI search terms settings"> |

| Schedules | Background logs |
| :---: | :---: |
| <img src="assets/screenshots/v4.8/settings_schedules.png" width="400" alt="Schedule settings per account"> | <img src="assets/screenshots/v4.8/background_logs.png" width="400" alt="Background logs window"> |

</details>

<details>
<summary><b>Watch it work in Edge</b> (large GIFs, about 40 MB)</summary>

<br>

| Searches | Visual Search |
| :---: | :---: |
| <img src="assets/screenshots/perform_searches_v4.4.gif" alt="Searches being typed into Bing"> | <img src="assets/screenshots/visual_search_demo_v4.2.gif" alt="An image being uploaded to Bing Visual Search"> |

| Daily Set and claiming points | Switching result tabs |
| :---: | :---: |
| <img src="assets/screenshots/daily_sets_demo_v4.0.gif" alt="Daily Set cards being completed on the new dashboard"> | <img src="assets/screenshots/tab_perform.gif" alt="Switching between Bing result tabs"> |

<sub>Recorded with earlier versions and sped up. Real runs include random waits.</sub>

</details>

---

## Command line

The command line uses the same engine as **Background auto-run**. The commands below run from source; `AutoRewarder_CLI.py` takes the same options without `--headless`.

```bash
# Run every enabled schedule that hasn't run today
python AutoRewarder.py --headless

# Run one account with its own counts
python AutoRewarder.py --headless --account "Main" --pc 30 --mobile 20

# Run it again on the same day
python AutoRewarder.py --headless --account "Main" --force

# Do the Daily Set first and show the browser
python AutoRewarder.py --headless --account "Main" --daily-first --visible
```

| Option | What it does | Without it |
| :--- | :--- | :--- |
| `--account` | Runs only this account (name or id) | Runs all enabled schedules, one after another |
| `--pc` | Number of PC searches (needs `--account`) | Uses the account's schedule |
| `--mobile` | Number of mobile searches (needs `--account`) | Uses the account's schedule |
| `--force` | Runs even if the account already ran today | Skips accounts that already ran today |
| `--daily-first` | Does the Daily Set and More Activities before the PC searches | Uses your saved setting (off by default) |
| `--visible` | Shows the browser for this run only | Keeps the browser hidden |

---

## Where your data is stored

Everything stays on your computer, apart from your normal Edge profile:

| | Folder |
| :--- | :--- |
| **Windows** | `%LOCALAPPDATA%\AutoRewarder` |
| **Linux** | `~/.local/share/AutoRewarder` (the folders keep the old name, so your accounts stay) |
| **Portable** | The `config` folder next to the executable, if there is one |

<details>
<summary><b>What is inside</b></summary>

```text
settings.json          # App settings, including your AI key if you set one (plain text)
accounts.json          # List of accounts
accounts/
└── <account_id>/
    ├── EdgeProfile/   # Edge profile with this account's sign-in
    ├── history.json   # Searches of the last 90 days
    ├── status.json    # What has been done today
    ├── stats.json     # Points balance and activity counters
    └── meta.json      # Setup state and schedule
background_log.txt     # Log of background runs
```

</details>

> [!WARNING]
> `EdgeProfile` holds a signed-in session and `settings.json` may hold an API key. Don't share this folder.

---

## Development

**Built with** Python 3.12, [Selenium](https://www.selenium.dev/), [pywebview](https://pywebview.flowrl.com/), [pystray](https://pypi.org/project/pystray/), [Pillow](https://github.com/python-pillow/Pillow) and [nlpaug](https://github.com/makcedward/nlpaug). The interface is plain HTML, CSS and JavaScript, with the scene drawn on a canvas. Linux also uses [PySide6](https://doc.qt.io/qtforpython-6/index.html) and [PyGObject](https://pygobject.gnome.org/).

### Run from source

```bash
git clone https://github.com/EnderMagician/MinecrosoftRewards.git
cd MinecrosoftRewards
```

```powershell
# Windows
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

```bash
# Linux
python3 -m venv .venv
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
python AutoRewarder.py
```

### Test

```bash
pip install -r requirements-dev.txt
python -m pytest
black --check .
flake8
mypy .
```

More than 400 tests cover the engine and the interface. The interface tests open the real pages in a hidden Edge with made-up data; no test signs in or contacts Microsoft. See [CONTRIBUTING.md](CONTRIBUTING.md) before you open a pull request.

### Build

| Result | Command | Output |
| :--- | :--- | :--- |
| App folder | `pyinstaller --noconfirm --clean AutoRewarder.spec` | `dist/MinecrosoftRewards/` |
| Portable, one file | `pyinstaller --noconfirm --clean AutoRewarder_Portable.spec` | `dist/MinecrosoftRewards.exe` (Linux: `dist/MinecrosoftRewards`) |
| Windows installer | `& "C:\Program Files (x86)\Inno Setup 6\iscc.exe" AutoRewarder.iss` (PowerShell, after the app folder) | `dist/MinecrosoftRewards-Setup-v<version>.exe` |

> [!WARNING]
> On Linux the first two builds use the same path, `dist/MinecrosoftRewards`. Empty `dist/` between them.

Pushing a `v*` tag builds the installer and publishes the release on GitHub.

<details>
<summary><b>Project structure</b></summary>

```text
├── AutoRewarder.py            # Desktop app: window, tray, single instance
├── AutoRewarder_CLI.py        # Headless runner
├── src/
│   ├── api.py                 # Bridge between the interface and the engine
│   ├── config.py              # Paths, version and platform constants
│   ├── batch_pacing.py        # Order, pauses and extra searches for Run all
│   ├── batch_eta.py           # Time-left estimate
│   ├── run_coordinator.py     # Lets only one run work at a time
│   ├── single_instance.py     # Shows the running window on a second start
│   ├── keep_awake.py          # Keeps Windows awake during a run
│   ├── json_store.py          # Safe reading and writing of data files
│   ├── errors.py              # Short, readable error messages
│   ├── utils.py               # Typing helpers and update check
│   ├── accounts/              # Accounts, their details and app settings
│   ├── emulator/              # Edge driver and human-like input
│   ├── search/                # Search loop, history, AI terms, interests, language
│   ├── dailytasks/            # Daily Set and More Activities, both dashboards
│   └── stats/                 # Points balance and counters
├── gui/
│   ├── index.html             # Main window, Settings and Accounts
│   ├── dashboard.html         # Statistics
│   ├── history.html           # Run history
│   ├── background_logs.html   # Background logs
│   ├── scene.js               # Pixel-art scene, sprites and eyes
│   ├── mascot.js              # Baby void dragon behaviour, beams and reactions
│   ├── enderman.js            # Visiting Endermen, spots and particles
│   ├── script.js              # Main window logic
│   ├── settings.js            # Accounts overlay logic
│   ├── control-state.js       # State of switches and buttons
│   ├── tokens.css             # Shared colours and type
│   └── assets/fonts/          # Jersey 15 pixel font and its licence
├── assets/                    # Icons, search terms, interests, images
├── tests/                     # Engine tests, and interface tests in tests/gui/
├── .github/workflows/         # Lint and release jobs
├── AutoRewarder.spec          # PyInstaller build
├── AutoRewarder_Portable.spec # PyInstaller one-file build
└── AutoRewarder.iss           # Inno Setup installer
```

</details>

---

## Roadmap

- [ ] Typos that match other keyboard layouts (AZERTY, QWERTZ and more)
- [ ] Explore on Bing
- [ ] Search terms per region (US, UK, CA, AU, IN and more)
- [ ] Keyboard shortcuts
- [ ] A proxy per account

---

## Help, credits and support

Start with [Troubleshooting](USER_GUIDE.md#troubleshooting) and the [FAQ](USER_GUIDE.md#faq) in the user guide.

MinecrosoftRewards was called AutoRewarder up to version 4.7.0. It is a fork of [**safarsin/AutoRewarder**](https://github.com/safarsin/AutoRewarder), the original project. Issues and Discussions are turned off here, so use the original project's, and mention that you run this fork:

- [Issues](https://github.com/safarsin/AutoRewarder/issues) for bugs and feature requests
- [Discussions](https://github.com/safarsin/AutoRewarder/discussions) for questions and ideas

If MinecrosoftRewards is useful to you, you can buy its original author a coffee:

[![Buy Me a Coffee](https://img.shields.io/badge/Buy_Me_A_Coffee-FFDD00?style=for-the-badge&logo=buy-me-a-coffee&logoColor=black)](https://www.buymeacoffee.com/safarsin)

Released under the [MIT License](LICENSE). The Jersey 15 font is under the [SIL Open Font License](gui/assets/fonts/OFL.txt).

---

## Disclaimer

Using automation with third-party services may violate their terms of service. You are responsible for how you use MinecrosoftRewards.

This is an unofficial project. It is not affiliated with or endorsed by Microsoft or Mojang. Microsoft Rewards, Bing, Edge and Minecraft are trademarks of the Microsoft group of companies.
