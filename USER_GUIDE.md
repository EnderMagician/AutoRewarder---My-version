# MinecrosoftRewards — User Guide

Welcome! This guide will help you get started with MinecrosoftRewards and explain all its features. No programming knowledge required.

> [!NOTE]
> **For screenshots and demo, see the [Screenshots](README.md#screenshots) section in the README.**

---

## Table of Contents

### Getting Started
- [Installation](#installation)
- [First Run & Setup](#first-run--setup)

### Using MinecrosoftRewards
- [Starting a Session](#starting-a-session)
- [Daily tasks only](#daily-tasks-only)
- [Visual Search](#visual-search)
- [What's Happening?](#whats-happening)
- [Search behavior](#search-behavior)

### Settings & Automation
- [Understanding the Settings](#understanding-the-settings)
- [Rewards Dashboard](#rewards-dashboard)
- [Show automation cursor](#show-automation-cursor)
- [Browser visibility](#browser-visibility)
- [Task availability and run order](#task-availability-and-run-order)
- [Force daily tasks & visual search](#force-daily-tasks--visual-search)
- [Run all accounts pacing](#run-all-accounts-pacing)
- [Autostart & Daily Run Time](#autostart--daily-run-time)
- [Search interests](#search-interests)
- [AI-generated search terms (LLM)](#ai-generated-search-terms-llm)
- [Scheduled runs](#scheduled-runs)
- [Managing accounts](#managing-accounts)
- [System Tray & Application Exit](#system-tray--application-exit)

### Activity
- [Run History](#run-history)
- [Statistics Dashboard](#statistics-dashboard)
- [Background logs](#background-logs)
- [Tips & Best Practices](#tips--best-practices)
- [Runtime Data](#runtime-data)

### Troubleshooting & Support
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)

---

## Installation

MinecrosoftRewards is available for Windows (installer and portable) and Linux.

For download links and installation instructions, please refer to the [Install](README.md#install) section in the README.

---

## First Run & Setup

On first launch, MinecrosoftRewards starts with no accounts. You will see an empty state with an **Add account** button (also available inside the **Accounts** overlay from the header).

### What is First Setup?

First Setup creates a dedicated Edge profile for each account. This keeps it separate from your personal browsing data and lets you manage multiple Rewards accounts safely.

### How to Complete First Setup

1. Click **Add account**
2. Enter a name for the account
3. Microsoft Edge opens. Sign in to the Rewards account for this profile.

<img src="assets/screenshots/new_sign_in/sign_in_2.png" width="400">

4. Close the browser window when done
5. The account will show as **Ready**

### Multiple Accounts

Adding another account is slightly different, so please follow these steps:

1. Click **Add account**
2. Enter a name for the new account
3. Microsoft Edge opens again, but this time it will suggest you automatically sign in. Do NOT accept the sign-in prompt. Instead, click **No, thanks** or **x**.

<img src="assets/screenshots/new_sign_in/sign_in_3.png" width="400">

4. Then click the profile icon in the top right corner of Edge and choose **Add new account**.

<img src="assets/screenshots/new_sign_in/sign_in_4.png" width="400">
<img src="assets/screenshots/new_sign_in/sign_in_5.png" width="400">

5. After signing in to the new account, the profile tab should look like this:

<img src="assets/screenshots/new_sign_in/sign_in_6.png" width="400">

6. Make sure you see the new account here. If you see the old account, click **Sign out** and sign in with the new account. If you see the new one, just refresh the page and it should show as signed in.

<img src="assets/screenshots/new_sign_in/sign_in_2.png" width="400">
<img src="assets/screenshots/new_sign_in/sign_in_1.png" width="400">

> [!IMPORTANT]
> Go to the Rewards dashboard and accept terms and cookies for the new account to make sure it's fully set up.

7. Close the browser window when done

> [!NOTE]
> Repeat this to add more accounts.

---

## How to Use

### Starting a Session

1. Open MinecrosoftRewards (the **Outer Islands** main window displays each account as an End-stone pillar with a glowing crystal; with more than 8 accounts, use the `<` / `>` arrow stones to switch pages)
2. Click the **End Crystal** on top of an account's pillar to select it (gray crystals open First Setup; teal-green = done today; violet = ready; amber = needs attention)
3. Set PC and Mobile query counts (PC 0-130, Mobile 0-99) by typing or clicking `−` / `+`. Set one to 0 to skip it. Your preferred search limits are saved automatically and will load on your next launch.
4. Use the three **Eye-of-Ender switches** below the portals (**open eye = on**, **closed eye = off**):
   - **Daily tasks only** — skips PC and Mobile searches (dims the count boxes) and runs only dashboard tasks.
   - **Include Daily tasks** — adds the Daily Set and visual search to **Run all** batches (saved across restarts).
   - **Browser hidden / Browser visible** — open the eye to watch Edge during runs, or close it to hide the browser.
5. Click the **Start run** portal for the selected account, or the **Run all** portal to run every ready account in turn.
6. The baby void dragon hovers beside the active account with a healing beam from its crystal (the pillar fills with light as searches finish), naps when idle or during coffee breaks, reacts when clicked, and chases visiting Endermen when you click one. Click the **points** readout for **Statistics**, the **activity log** for **History**, or the header icons for **Background logs**, **Accounts**, and **Settings**.
7. To interrupt the run at any time, click the **Stop** button next to the status line — it appears whenever a run is active, closes the browser cleanly, and leaves no orphan processes behind.

> [!TIP]
> Closing the main window sends MinecrosoftRewards to the system tray. Use the tray icon to reopen the window or choose **Exit** to fully close the app.

### What's Happening?

- MinecrosoftRewards opens Microsoft Edge (you can watch it while the **Browser visible** eye is open)
- It searches the account's [search interests](#search-interests) (or random queries from a built-in list of +10k real search queries, or your own LLM provider if enabled)
- Each search behaves like a person searching (see [Search behavior](#search-behavior))
- By default, it runs the PC phase first, then the Mobile phase (iPhone emulation). If **Daily Set first** is enabled, the Daily Set and More Activities run before the PC searches.
- It may occasionally switch to Images/Videos/News tabs, or open a result and read it
- It takes "coffee breaks" every few searches and, now and then, a random pause
- If Schedule is enabled and Advanced scheduling is on, the run is paced across the schedule duration using the queries-per-hour target. You will see a clear "Done!" message in the logs when the advanced scheduling run fully completes.
- During the PC phase, it collects Daily Set + "More Activities" click-through tasks (once per day, per account), unless they are disabled in Settings or already completed with **Force Daily tasks** off. Locked cards, sweepstakes and promo banners are automatically skipped — only point-earning tasks are clicked.
- If enabled and not already completed with **Force visual search** off, Visual Search runs independently of Daily Tasks during the PC phase.
- On the new dashboard, if the Daily Set cannot be fully detected or its activities cannot be confirmed complete, it is not marked as done, so a later run can try again.
- The process continues until all searches are complete, or until you click **Stop**
- You'll see updates in the log window

If a new version is available, MinecrosoftRewards can show an update notification and a download link.

### Search behavior

Every session has its own pace (a typing and reading speed picked for that session), and each search goes like this:

1. **Sometimes a random pause** before it, about 1 in 10 searches for 15–60 s and about 1 in 30 for 1.5–4 minutes. These are on top of the coffee breaks, and the status bar counts them down. Turn them off in **Settings → Search pace → Random pauses**.
2. **Where it searches from:** most follow-up searches are typed into the results page's own search box, the way people refine a search. The rest start from the Bing homepage.
3. **Typing:** it clicks (or taps) the search box, then types at a human pace: quicker inside common letter pairs, a beat between words, an occasional hesitation, and now and then a slipped key that gets erased with Backspace.
4. **Reading:** on desktop, the page is scrolled with real mouse-wheel input in short bursts, with reading pauses, the occasional scroll back up and a little mouse movement. On mobile, it swipes.
5. **Sometimes it opens a result,** usually one of the top two, reads it for a while and comes back.

### Daily tasks only

If you've already done your searches manually (or just want to clean up the dashboard quickly), open the **Daily tasks only** eye before starting. The run skips both Bing search phases and goes straight to the Rewards dashboard to harvest the Daily Set/More Activities cards + Visual Search task.

This toggle skips searches; it does not turn on Rewards tasks disabled in Settings. Anything already marked as done for today is skipped, and the log says so — see [Force daily tasks & visual search](#force-daily-tasks--visual-search) to run it again anyway.

### Visual Search

This feature uses a rotating pool of base images, random cropping, and varied JPEG compression to create a large number of distinct upload variants, which helps the bot behave more like a real user while reducing the chance of hash-based detection.

The visual-search flow is designed to:
- run as part of the daily task cycle or after the PC phase, if the task is not already completed
- start from the Rewards **"Visual search streak"** mission's own link, read off your dashboard — Rewards credits the mission only for a search started there, so a search from a bare `bing.com` runs without ever ticking it
- produce 54,684 unique variations per image, generating over 1.6 million different upload variants to keep your account safe
- keep the process human-like with natural mouse movement, randomized delays, and natural page scrolling after upload
- re-read the mission's progress afterwards (`Activity: 0/1` → `1/1`) and leave the day unmarked when Rewards did not count the search, so the next run tries again

> [!NOTE]
> The app tracks visual-search completion per day and per account, so the task does not get repeated. Turn on **Settings → Daily tasks → Force visual search** to run it again anyway.

### After Completion

- The **Start run** and **Run all** portals become available again
- You can start another session or close the app
- The run is added to your [run history](#run-history)
- If you stopped the run via **Stop**, partial progress is kept (whatever searches and daily-task clicks already happened are credited as usual)
- Closing the window sends MinecrosoftRewards to the system tray; use the tray icon to reopen or **Exit** to fully close the app

---

## Understanding the Settings

Open the Settings window with the gear icon in the top-right corner. Six sections sit along the Chorus plant on the left (**General**, **Daily tasks**, **Search pace**, **Run all**, **Search terms**, **Schedules**), one shown at a time and fully keyboard reachable. **Save** applies changes across all six sections; if a field is invalid, Settings jumps straight to its section. The **Accounts** overlay opens from the accounts icon in the header, showing one floating island per account with outlined buttons to **Run setup again**, rename, or delete.

### Rewards Dashboard

This per-account setting lives inside each account card in **Settings → Schedules**. It determines which version of the Microsoft Rewards page layout the bot should interact with. You can choose from the following options:

- **Auto (detect):** The bot will automatically identify and use the correct dashboard layout for your account.
- **Legacy:** Forces the bot to use the older Rewards dashboard layout.
- **New:** Forces the bot to use the updated, new Rewards dashboard layout.

### Show automation cursor

In **Settings → General**, **Show automation cursor** draws a red dot where the bot moves the mouse, turning green on clicks. The dot is added to the web page itself, so Bing's own scripts can see it. It's off by default; turn it on only while you're watching a run.

### Browser visibility

The third eye switch on the main window controls whether you can see Microsoft Edge while searches are happening.

- **Browser visible** (open eye, the default): you see the Edge window performing the searches
- **Browser hidden** (closed eye): Edge runs in the background, and you only see the log

**Why would you hide the browser?**
- Less distracting if you're working on something else
- Slightly faster performance since it doesn't have to render the browser window what will save system resources (RAM/CPU)

### Manual Search Delays

In **Settings → Search pace**, you can configure the random delay between manual search queries.

- **Shortest wait (s)** — the shortest possible pause between searches
- **Longest wait (s)** — the longest possible pause between searches
- Allowed values range from **0 to 1,800 seconds**
- The default range is **4–10 seconds**

For each search, MinecrosoftRewards randomly selects a delay between the configured minimum and maximum values. This allows you to make manual search runs faster or spread them out more gradually.

The values are saved in the application settings and reused during future manual runs.

> [!NOTE]
> These settings apply to normal manual runs only. Scheduled runs and runs using Advanced Scheduling from GUI use their own pacing rules and do not use the configured manual delay range.

### Run all accounts pacing

**Run all** goes through every ready account in turn using each account's saved schedule counts. By default it paces that batch the way a person would, instead of opening one account right after another in the same order with the same counts every day. These options are in **Settings → Run all**:

- **Humanize batch runs** — the master switch. Turn it off to get the old behavior: every account immediately, in list order, with exact counts.
- **Shuffle account order** — the accounts run in a different order on every batch.
- **Account pause min / max (m)** — a random wait before each account after the first, **4–15 minutes** by default (0–240 allowed). Short waits are more likely than long ones. The main window shows which account is up next and a countdown.
- **Mix PC and Mobile order** — about half the accounts start with their Mobile searches. Daily tasks always run with the PC searches.
- **Device pause min / max (s)** — a random wait when switching from one to the other, **30–180 seconds** by default (0–1,800 allowed).
- **Extra searches (%)** — each account's PC and Mobile counts are treated as a minimum, and the batch adds a random number of searches on top, up to this percentage (**15%** by default, 0–50 allowed). The totals change from day to day, and an account never runs fewer searches than you set. A count of 0 stays at 0.

The log starts each batch with the plan it chose, for example `Batch plan: Work (PC 33, Mobile 21, Mobile first) → Personal (PC 30, Mobile 22)`. If one account runs into an error, finishes short, or loses its browser, the batch **does not stop** — it moves on to the remaining accounts, then runs **one automatic retry pass** at normal pace covering only the missing searches or tasks (skipping tasks that already ran or succeeded). At the end, the batch prints one plain-language summary line naming any account that still needs attention, and turns its pillar crystal amber until that account runs again. Pressing **Stop** during a run, pause, or retry ends the batch right away. Accounts that already finished all searches are skipped when you run the batch again.

**Time left:** while a batch runs, the main window shows an estimate in the status line, after the account (for example `about 52 min left`; hover it for the finish time). The log also gives it at the start and at each account, for example `Batch time left: about 52 min (done around 15:20)`. The estimate starts from the expected time per search (your delay, typing and reading, plus the average share of coffee breaks and random pauses), then follows the pace the batch actually runs at. The pauses between accounts are known in advance and count exactly. Accounts with Advanced Scheduling count as their run duration.

> [!NOTE]
> A batch of 3 accounts now takes about 10–30 minutes longer than before because of the pauses. Accounts with Advanced Scheduling turned on still spread their searches over their own run duration.

### Task availability and run order

In **Settings → Daily tasks**, these eyes control which Rewards tasks can run:

- **Daily tasks** allows the Daily Set and More Activities to run.
- **Visual search** works independently, so it can still run when Daily tasks are off.

Both are **on by default**. In a normal run, turning one off skips that task type without changing the search phases. These settings are separate from the main-screen **Daily tasks only** toggle, which skips searches, and from the **Force** toggles below, which control whether completed tasks may run again.

The same section contains **Daily Set first**. It is **off by default**, so PC searches run before the Daily Set. Turn it on to run the Daily Set and More Activities before PC searches.

### Force daily tasks & visual search

MinecrosoftRewards records, per account and per day, that the Daily Set and the Visual Search have been done, so a second run of the same day skips them. In **Settings → Daily tasks**, two toggles let you override that record:

- **Force Daily tasks:** runs the Daily Set and More Activities even when today is already marked as done. Cards that are genuinely complete are still skipped by the card-level detection, so a forced run on a real already-done day just confirms the state.
- **Force visual search:** runs the visual search even when today is already marked as done. A different image is picked each time, so nothing is uploaded twice.

If the Daily Set or the visual search runs into an error, it is skipped with a warning in the log. The searches still run, and **Run all** moves on to the next account.

Both are **off by default**, which keeps the normal behaviour: what already ran today is not redone. A Force toggle does not enable a task type that is disabled in [Task availability](#task-availability-and-run-order).

### Search interests

Each account searches like one person with a few hobbies, instead of picking random queries from a huge list. There are 10 search profiles, each with 4 interests: one game, one film series, one kind of manga, and one everyday subject.

| Profile | Game | Films | Manga | Everyday questions |
| :--- | :--- | :--- | :--- | :--- |
| Dark fantasy | Elden Ring | The Lord of the Rings | Dark fantasy manga | Medieval history & mythology |
| Sci-fi | Cyberpunk 2077 | Star Wars | Mecha manga & anime | Space & astronomy |
| Builder & magic | Minecraft | Harry Potter films | Isekai manga | DIY & home improvement |
| Competitive & superheroes | League of Legends | Marvel Cinematic Universe | Shonen battle manga | Fitness & workouts |
| Horror | Resident Evil | The Conjuring universe | Horror manga | Health & sleep |
| Adventure & travel | Zelda: Tears of the Kingdom | Indiana Jones | Adventure fantasy manga | Travel & geography |
| Strategy & money | Civilization | Dune films | Strategy & mind-game manga | Economics & personal finance |
| Cars & sports | Forza Horizon 5 | Fast & Furious | Sports manga | Car care |
| Cozy & cooking | Stardew Valley | Studio Ghibli films | Slice-of-life & romance manga | Cooking & recipes |
| Mystery & tech | Grand Theft Auto | James Bond | Mystery & detective manga | Tech help |

- **One profile per account.** A new account gets a profile that no other account uses, the first time it searches, and keeps it. With more than 10 accounts, the least-used profile is reused.
- **Change it** in **Settings → Schedules → (open the account) → Search interests**. The list shows which other accounts already use each profile. **Random mix (no profile)** brings back the old random queries for that account.
- **Related searches.** A run moves in short streaks of 1–3 searches about the same thing, such as a boss, a character or a film, then moves on. Each run leans toward some interests more than others, and Mobile searches lean toward the everyday questions.
- **No repeats in a row.** Queries the account searched in the last 10 days are held back while fresh ones are left. A few searches in every run (about 5–15%) still come from the general list.
- **With AI enabled**, the provider is asked for queries about the account's interests, so you get the same focus with more variety.

### AI-generated search terms (LLM)

By default, MinecrosoftRewards draws its searches from a large built-in list of English queries. If you'd prefer searches that look natural in **your own language**, turn on **Settings → Search terms → Write search terms with AI** and provide your own LLM API key (bring-your-own-key).

- **Provider & model:** Choose OpenAI, OpenAI-compatible, Anthropic, or Google Gemini. Leave **Model** empty to use a sensible model for that provider, or type the model id from your provider's documentation.
- **Base URL (OpenAI-compatible only):** Enter the endpoint URL for services that expose an OpenAI-style API (e.g. Groq, OpenRouter, or a local server) such as `https://api.example.com/v1`. If the URL does not end in `/v1`, MinecrosoftRewards appends it automatically.
- **API key:** Paste a key from your chosen provider. You create one on the provider's own site (OpenAI Platform, Anthropic Console or Google AI Studio). The key is stored locally in your `settings.json` (plain text) and is only sent to that provider to request queries — no personal data is shared.
- **Language:** Leave **`auto`** to follow the language of the computer running MinecrosoftRewards (detected automatically), or type a locale such as `fr-FR`, `it-IT`, or `en-US` to force one.

When the in-memory pool of generated queries runs short, MinecrosoftRewards asks the provider for a fresh batch in your language, about the account's [search interests](#search-interests) unless it is set to Random mix, and keeps the unused queries for later searches while the app is running. Generated queries are filtered against the account's recent searches. If generation fails for any reason — no key, an invalid key, an exceeded quota, or no internet — or returns too few queries, the built-in lists fill the gap, so your run always completes.

> [!NOTE]
> Using an LLM provider may incur costs on your provider account, depending on their pricing. Query generation uses very few tokens per run.

### Autostart & Daily Run Time
When enabled, MinecrosoftRewards uses your operating system's native task scheduler (Windows Task Scheduler or Linux systemd) to launch headless runs in the background.

- **Independent Schedules:** You can set a specific **Daily run time** (HH:MM) for each account individually on its account page in Settings.
- **Missed Run Catch-up:** If your computer is turned off or asleep during a scheduled time, the run is not lost. The system will automatically catch up and execute the task as soon as the computer is available again.
- **Smart Deduplication:** If you manually start a run before a delayed catch-up task fires, MinecrosoftRewards detects this and safely skips the scheduled run to prevent double execution.

To disable automated background runs, turn off **Settings → General → Background auto-run** or disable scheduling for specific accounts.

> [!TIP]
> **For Multi-Account Users:** Accounts scheduled for the same time will automatically **wait in turn and run one after another** until the end of the day they started on (if a batch run starts while scheduled runs are waiting, the batch takes priority and any account it finishes is skipped by its waiting scheduled task). You can still stagger run times if you prefer more spacing between accounts.

### Managing accounts

Open the **Accounts** overlay from the accounts icon in the top-right header. Each account sits on a floating island with its status crystal (green when done today, violet when ready, amber when it needs attention, gray when setup is pending) and buttons to **Run setup again**, **rename**, or **delete** it — deleting removes the browser profile, history and daily-set status for good. **Add account** at the bottom starts the setup flow for a new account. Switching the active account is done by clicking its crystal on the main screen.

The project link on GitHub is available in **Settings → General**.

### System Tray & Application Exit
By default, clicking the "X" on the main window sends MinecrosoftRewards to the system tray. This allows the application to remain active for background tasks.

- You can click the tray icon to reopen the interface, or right-click it and select **Exit** to fully terminate the process.
- **Close to tray toggle:** If you prefer the application to completely shut down when you click the "X" button, turn off **Settings → General → Close to tray**.
- **Opening it again:** only one MinecrosoftRewards window can be open. If you start the app while it is already running, also when it is hidden in the tray, the running window comes to the front instead. Scheduled background runs are separate and keep working.
- **Closing during a run:** when the app really closes (**Exit**, or the X with **Close to tray** off), a run in progress is stopped first. A First Setup that is still open is cancelled: its Edge window closes and an account you were just adding is removed again.
- *Note: Changing **Close to tray** takes effect the next time the app starts.*

### How to check if it's running or stop it (Task Manager)

If the MinecrosoftRewards window is open, the in-app **Stop** button is the cleanest way to halt a run — it closes the browser, kills the WebDriver, and leaves no orphan Edge processes behind.

For background runs (Autostart or CLI mode) where there's no visible window, use Task Manager:

**To check status or force stop:**
1. Open **Task Manager** (`Ctrl + Shift + Esc`).
2. Look for `MinecrosoftRewards.exe` in the **Processes** tab.
3. If it's there, the bot is active.
4. To stop the bot, right-click `MinecrosoftRewards.exe` and select **End task**.

<img src="assets/screenshots/tasks.jpg" width="400">

> [!NOTE]
> If you see the process using some CPU and Network, it means it's currently performing searches.

### Scheduled runs

Each account has its own card in **Settings → Schedules**. The main schedule eye switch turns on automated background runs, and also controls how your manual GUI runs behave.

> [!NOTE]
> The manual search delay settings do not affect scheduled runs. Standard scheduled runs and Advanced Scheduling use their own pacing logic.

**Standard Schedule**
Turn on the schedule eye on the account's card, but leave **Advanced scheduling** *off*. The bot will run automatically at the configured time for this account, processing the PC and Mobile queries in one go.

**Advanced Scheduling**
Turn on **both** the schedule eye and **Advanced scheduling**. This changes the bot's behavior entirely: instead of doing all searches at once, it safely spreads your queries across the specified **Run duration**. To mimic human behavior, the breaks between batches are randomized (+/- 25%), meaning the actual total run time will naturally vary (e.g., a 3-hour schedule may finish in 2.5 to 3.5 hours).

You can use scheduling in two ways:
* **Automated Background Runs:** Runs triggered automatically when using **Background auto-run** or headless CLI.
* **Manual GUI Runs:** If **Advanced scheduling** and the schedule eye are both on, clicking **Start run** on the main screen will respect these settings. It will spread the total queries across your specified run duration.

*(Note: If the schedule eye is off, manual GUI runs will always use the classic run).*

> [!WARNING]
> **Safety First:** If your **Queries / hour** and **Run duration (h)** settings conflict (for example, setting 30 QPH for 90 total but a long 9-hour duration), the bot will prioritize the **Run duration**. It will stretch your searches over the entire time period to look like a natural human user and keep your account safe.

> [!IMPORTANT]
> Make sure that your PC is connected to the internet while the bot is running. On Windows the app keeps an idle PC awake during a run (the screen may still turn off). If the PC sleeps anyway, for example because you closed the lid, the run opens a new browser afterwards and continues with the remaining searches. If the internet drops, the searches wait up to five minutes for it to come back.

---

## Run History

Click the **History** button beside the activity log (or click the log itself). A window opens with the selected account's latest runs, newest first:

- the result (completed, stopped or failed) and when the run ended;
- the number of PC and Mobile searches and tasks;
- the points of that run;
- for a run that did not finish, the reason in plain words.

The single searches (date, time, search term, result) are kept in a separate file per account, `history.json`, for **90 days**. Older entries are removed the next time that account searches. See [Runtime Data](#runtime-data) for its place.


## Statistics Dashboard

Click the **points** readout on the main screen to open the statistics dashboard.

The dashboard shows:

- current scraped Microsoft Rewards points balance;
- points earned during the last run;
- PC and Mobile search totals;
- Daily Set and other task activity;
- per-day activity charts;
- a summary across multiple accounts.

## Background logs

To view background logs, click the **Background logs** icon in the top-right header of the main window. The log window shows output from scheduled and headless runs and includes a **Refresh** button.

> [!NOTE]
> You can find the file paths for your search log, background logs, and settings in the [Runtime Data](#runtime-data) section.


---

## Tips & Best Practices

### ✅ Do's

- Start with a small number (5-10 searches) on your first try to test
- Let the app run uninterrupted for best results
- Check your internet connection before starting

### ❌ Don'ts

- Don't do all your searches in one quick burst. Rushing your searches can trigger the anti-fraud systems.
- Don't manually interact with the MinecrosoftRewards Edge profile while it is running (you can still use your main profile)
- Don't use Bing while MinecrosoftRewards is performing searches (it may be detected as unusual activity)
- Don't force-close the app while a session is running
- Don't modify files in runtime directories manually
- Don't run multiple MinecrosoftRewards instances simultaneously
- Don't run multiple accounts at the same time
- Don't run multiple accounts from the same IP address

### Recommended Usage

To keep your accounts safe and avoid detection, we highly recommend following one of these methods:
1. **Use Advanced Scheduling:** Automate your searches to safely space them out.
2. **Set a Realistic Run Duration:** Give the bot enough time (e.g., several hours) to naturally spread out the queries across the day.
3. **Manual Alternative:** If you prefer not to use the advanced scheduler, run the bot manually in several short sessions at different times throughout the day, rather than doing everything at once.
4. **Mix up your searches:** Vary the number of searches each time to mimic natural behavior.
5. **Use hide-browser mode:** Enable this if you want to do other work while the bot runs in the background.

## Runtime Data

MinecrosoftRewards stores your settings, search history, logs, and account profiles in a dedicated data folder. Depending on your OS and whether you use a portable version, these files are located in different directories.

If you need to access these files directly (e.g., for backup or troubleshooting), see the [Where your data is stored](README.md#where-your-data-is-stored) section in the README for paths and directory structures.

---

## Troubleshooting

**Edge WebDriver not found or outdated:**
- Ensure Microsoft Edge is installed
- Try restarting the application (Selenium Manager will auto-download driver)
- Check that Edge version is up to date
- In the **Accounts** overlay in the header, choose **Run setup again** for the affected account

**`session not created: DevToolsActivePort file doesn't exist` / Edge failed to start:**
- Close MinecrosoftRewards and any Edge windows
- Kill all Edge and WebDriver processes:
  - **Windows:** Open Task Manager and end all `msedge.exe` processes (and `msedgedriver.exe` if present).
  - **Linux:** Run `pkill -f msedge` and `pkill -f msedgedriver` in your terminal.
- Open Edge normally and complete any pending updates at `edge://settings/help`
- Re-run MinecrosoftRewards
- If it still fails, open the **Accounts** overlay in the header and choose **Run setup again**

**Application crashes on startup:**
- In the **Accounts** overlay in the header, delete the affected account or choose **Run setup again**
- Verify dependencies: `pip install -r requirements.txt` if running from source
- Check system logs for error details:
  - **Windows:** Check Windows Event Viewer.
  - **Linux:** Run the app from the terminal to see the traceback output directly.

**Searches not completing:**
- Verify internet connection
- Check that Edge is not blocked by antivirus/firewall

**"No account selected" or "Setup pending":**
- Add an account and complete First Setup before starting

---

### Need Help?

If your issue isn't listed, please open an issue on GitHub.

---

## FAQ

**Q: Is MinecrosoftRewards safe?**

A: MinecrosoftRewards is completely free of viruses and malware. The project is fully open-source, so you are welcome to inspect the code yourself. It also isolates its activity in a separate browser profile to protect your personal data.

**Q: Will this ban my Microsoft Rewards account?**

A: Microsoft Rewards' Terms of Service prohibit automation. Use at your own risk.
MinecrosoftRewards is designed to mimic human behavior using advanced scheduling, realistic search queries, and W3C Actions (Bezier curves, human-like typing) to reduce the risk of detection. However, there is always a possibility of account suspension if detected such as searching with Bing while MinecrosoftRewards is running or running multiple sessions at the same time.

**Q: How many searches can I do per day?**

A: You can run as many sessions as you want. The UI allows PC (0-130) and Mobile (0-99) per run, but Microsoft Rewards limits depend on region and account status. Running additional sessions may increase the risk of account restrictions.

**Q: Why does it ask me to do First Setup?**

A: First Setup creates a separate browser profile for each account. You only need to run it once per account.

**Q: What if the app freezes?**

A: You can force-close it (Ctrl+Alt+Delete → Task Manager → MinecrosoftRewards → End Task). Your history/settings will be preserved.

**Q: Why doesn't the app close when I click X?**

A: Closing the window sends MinecrosoftRewards to the system tray so it can keep running. Use **Exit** in the tray menu to fully close the app.

**Q: Can I run this on Mac or Linux?**

A: MinecrosoftRewards officially supports Windows (installer and portable) and Linux (standalone executable). This fork's [Releases page](https://github.com/EnderMagician/MinecrosoftRewards/releases/latest) has the Windows installer; the portable Windows and Linux archives are on the [original project's Releases page](https://github.com/safarsin/AutoRewarder/releases/latest) and don't include this fork's changes. macOS is not officially supported.

---

**Last Updated**: December 2026

**Version**: 4.8.0

Enjoy using MinecrosoftRewards! 🎉
